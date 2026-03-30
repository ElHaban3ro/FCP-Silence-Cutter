# fcpxml_generator.py
# Generacion de archivos FCPXML con los cortes de silencio aplicados.
# En vez de modificar el proyecto original, genera un PROYECTO NUEVO
# dentro del mismo evento y biblioteca. Asi FCP lo agrega sin conflicto
# y sin necesidad de dialogos de reemplazo.

import copy
import uuid
import xml.etree.ElementTree as ET
from fractions import Fraction

from fcpxml_parser import ClipInfo, parse_time


def fraction_to_fcpxml(frac):
    """Convierte una Fraction de Python al formato de tiempo de FCPXML.

    Ejemplos:
        Fraction(10, 1) -> "10s"
        Fraction(1234, 5678) -> "1234/5678s"
    """
    if frac.denominator == 1:
        return f"{frac.numerator}s"
    return f"{frac.numerator}/{frac.denominator}s"


def snap_to_frame(seconds, time_base=30000, frame_duration=1001):
    """Convierte segundos a una fraccion FCPXML alineada al framerate.

    FCPXML requiere que todos los tiempos esten en limites de fotograma.
    Para 29.97fps: time_base=30000, frame_duration=1001.
    Cada frame dura 1001/30000 segundos.

    El resultado siempre tiene denominador = time_base y numerador
    multiplo de frame_duration.

    Args:
        seconds: Tiempo en segundos (float).
        time_base: Denominador del framerate (30000 para 29.97fps).
        frame_duration: Numerador de la duracion de un frame (1001 para 29.97fps).

    Returns:
        String en formato FCPXML, ej: "1234000/30000s"
    """
    # Convertir segundos a unidades de time_base
    total_units = seconds * time_base
    # Redondear al frame mas cercano
    num_frames = round(total_units / frame_duration)
    snapped_units = num_frames * frame_duration
    return f"{int(snapped_units)}/{time_base}s"


def generate_cut_clips(clip, silences, mode="cut", time_base=30000, frame_duration=1001):
    """Genera nuevos elementos de clip divididos en los puntos de silencio.

    El proceso:
    1. Recorta (clamp) los silencios a los limites del clip, ya que ffmpeg
       reporta silencios sobre todo el archivo de media, no solo el tramo usado.
    2. Construye una lista de segmentos (audio, silencio, audio, silencio...)
    3. Segun el modo:
       - "cut": mantiene todos los segmentos (solo hace blade cuts)
       - "remove": descarta los segmentos silenciosos
    4. Genera un nuevo elemento XML por cada segmento resultante,
       con tiempos alineados al framerate del proyecto.

    Args:
        clip: ClipInfo del clip original.
        silences: Lista de (inicio, fin) en segundos relativa al compound/media.
        mode: "cut" para solo cortar, "remove" para eliminar silencios.
        time_base: Denominador del framerate (ej: 30000 para 29.97fps).
        frame_duration: Numerador de la duracion de un frame (ej: 1001 para 29.97fps).

    Returns:
        Lista de elementos ET.Element que reemplazan al clip original.
    """
    clip_start = float(clip.start)
    clip_end = float(clip.start + clip.duration)

    # Recortar silencios a los limites del clip
    clamped = []
    for s_start, s_end in silences:
        s_start = max(s_start, clip_start)
        s_end = min(s_end, clip_end)
        if s_start < s_end:
            clamped.append((s_start, s_end))

    if not clamped:
        return [clip.element]

    # Construir lista de segmentos: (inicio, fin, es_silencio)
    segments = []
    cursor = clip_start

    for s_start, s_end in clamped:
        if cursor < s_start:
            segments.append((cursor, s_start, False))
        segments.append((s_start, s_end, True))
        cursor = s_end

    if cursor < clip_end:
        segments.append((cursor, clip_end, False))

    if mode == "remove":
        segments = [seg for seg in segments if not seg[2]]

    # Generar un nuevo elemento XML por cada segmento
    new_clips = []
    timeline_offset = float(clip.offset)

    for seg_start, seg_end, is_silence in segments:
        seg_duration = seg_end - seg_start

        # Calcular duracion alineada al frame
        # Si queda en 0 despues del snap, descartar el segmento
        snapped_dur = snap_to_frame(seg_duration, time_base, frame_duration)
        if snapped_dur == f"0/{time_base}s" or snapped_dur == "0s":
            continue

        new_elem = copy.deepcopy(clip.element)
        snapped_start = snap_to_frame(seg_start, time_base, frame_duration)
        snapped_offset = snap_to_frame(timeline_offset, time_base, frame_duration)

        new_elem.set("offset", snapped_offset)
        new_elem.set("start", snapped_start)
        new_elem.set("duration", snapped_dur)

        # Sincronizar audioStart/audioDuration con start/duration
        # Si no se actualizan, FCP reproduce el audio del rango original
        if new_elem.get("audioStart") is not None:
            new_elem.set("audioStart", snapped_start)
        if new_elem.get("audioDuration") is not None:
            new_elem.set("audioDuration", snapped_dur)

        # Eliminar hijos que tienen offsets absolutos del clip original
        # y que ya no encajan en el rango del segmento cortado:
        # - asset-clips anidados (overlays, efectos de sonido)
        # - markers
        # Se conservan adjust-volume, adjust-crop y otros ajustes globales
        to_remove = []
        for child_elem in new_elem:
            tag = child_elem.tag
            if tag in ("asset-clip", "ref-clip", "mc-clip", "sync-clip", "marker"):
                # Verificar si el hijo cae dentro del rango del segmento
                child_offset = child_elem.get("offset")
                if child_offset:
                    child_offset_sec = float(parse_time(child_offset))
                    child_dur_sec = float(parse_time(child_elem.get("duration", "0s")))
                    # Si el hijo no se solapa con este segmento, eliminarlo
                    if child_offset_sec + child_dur_sec <= seg_start or child_offset_sec >= seg_end:
                        to_remove.append(child_elem)
        for elem in to_remove:
            new_elem.remove(elem)

        new_clips.append(new_elem)
        timeline_offset += seg_duration

    return new_clips


def apply_silences_to_fcpxml(tree, clips, silences_by_clip, mode="cut"):
    """Aplica los cortes de silencio al FCPXML, manteniendo el mismo proyecto.

    Conserva el nombre y UID del proyecto original para que FCP lo reemplace
    al importar, en vez de crear un proyecto duplicado.

    Args:
        tree: ElementTree obtenido de parse_fcpxml.
        clips: Lista de ClipInfo.
        silences_by_clip: Diccionario {indice_clip: [(inicio, fin), ...]}.
        mode: "cut" o "remove".

    Returns:
        Nuevo ElementTree listo para escribir.
    """
    tree = copy.deepcopy(tree)
    root = tree.getroot()

    # Extraer el framerate del formato principal del proyecto
    # frameDuration="1001/30000s" -> time_base=30000, frame_duration=1001
    time_base = 30000
    frame_duration = 1001
    for fmt in root.iter("format"):
        fd = fmt.get("frameDuration")
        if fd:
            fd = fd.rstrip("s")
            if "/" in fd:
                frame_duration, time_base = [int(x) for x in fd.split("/")]
            break

    # Aplicar los cortes en el spine del proyecto
    for project in root.iter("project"):
        for spine in project.iter("spine"):
            children = list(spine)

            for i, clip in enumerate(clips):
                if i not in silences_by_clip:
                    continue

                silences = silences_by_clip[i]
                new_clips = generate_cut_clips(clip, silences, mode, time_base, frame_duration)

                # Buscar el elemento original en el spine por offset y ref
                for j, child in enumerate(children):
                    if child.get("offset") == clip.element.get("offset") and \
                       child.get("ref") == clip.element.get("ref"):
                        spine.remove(child)
                        for k, new_clip in enumerate(new_clips):
                            spine.insert(j + k, new_clip)
                        break

    return tree


def write_fcpxml(tree, output_path):
    """Escribe el arbol FCPXML modificado a un archivo.

    El archivo resultante puede importarse directamente en Final Cut Pro."""
    tree.write(output_path, xml_declaration=True, encoding="UTF-8")
