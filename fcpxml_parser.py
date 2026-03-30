# fcpxml_parser.py
# Lectura y parseo de archivos FCPXML exportados desde Final Cut Pro.
# Extrae la informacion de los clips del timeline principal (spine)
# y resuelve las rutas a los archivos de media originales.
#
# Soporta:
# - asset-clip: clips que referencian directamente un asset (archivo de media)
# - ref-clip: clips compuestos que referencian un media (compound clip)
#   Para los ref-clips, se resuelve la estructura interna del compound
#   para poder mapear timestamps a los archivos de media correctos.

import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from fractions import Fraction
from urllib.parse import unquote


@dataclass
class CompoundSegment:
    """Un segmento dentro de un compound clip.
    Representa un asset-clip dentro de la sequence del media.

    Attributes:
        offset: Posicion del segmento dentro del compound (segundos).
        duration: Duracion del segmento (segundos).
        start: In-point dentro del archivo de media original (segundos).
        media_path: Ruta absoluta al archivo de media.
    """
    offset: float
    duration: float
    start: float
    media_path: str


@dataclass
class ClipInfo:
    """Representa un clip dentro del timeline de FCP.

    Attributes:
        name: Nombre del clip tal como aparece en FCP.
        offset: Posicion del clip en el timeline (en segundos, como Fraction).
        duration: Duracion del clip en el timeline (en segundos, como Fraction).
        start: Punto de entrada (in-point) dentro del media/compound (segundos).
        media_path: Ruta al archivo de media (para asset-clips).
        clip_type: Tipo de clip ("asset-clip" o "ref-clip").
        compound_segments: Lista de segmentos internos (solo para ref-clips).
        element: Referencia al elemento XML original para poder manipularlo.
    """
    name: str
    offset: Fraction
    duration: Fraction
    start: Fraction
    media_path: str
    clip_type: str
    element: ET.Element
    compound_segments: list = field(default_factory=list)


def parse_time(time_str):
    """Convierte el formato de tiempo de FCPXML a una fraccion de segundos.

    FCPXML usa dos formatos de tiempo:
    - Entero con sufijo: "10s" (10 segundos)
    - Fraccion con sufijo: "1234/5678s" (1234 dividido entre 5678 segundos)
    Se usa Fraction para evitar errores de punto flotante en las operaciones."""
    if time_str is None:
        return Fraction(0)
    time_str = time_str.rstrip("s")
    if "/" in time_str:
        num, den = time_str.split("/")
        return Fraction(int(num), int(den))
    return Fraction(time_str)


def _resolve_media_path(src):
    """Convierte una URL file:// a una ruta absoluta, decodificando %20 etc."""
    if not src:
        return ""
    if src.startswith("file://"):
        src = src[7:]
    return unquote(src)


def parse_fcpxml(xml_path):
    """Parsea un archivo FCPXML y extrae los clips del timeline.

    Args:
        xml_path: Ruta al archivo .fcpxml exportado desde FCP.

    Returns:
        Tupla de (tree, resources, clips):
        - tree: El arbol XML completo (para modificarlo despues).
        - resources: Diccionario {id_recurso: ruta_archivo}.
        - clips: Lista de ClipInfo con los clips del timeline.
    """
    tree = ET.parse(xml_path)
    root = tree.getroot()

    # Fase 1: Construir mapa de recursos (id -> ruta de archivo)
    resources = {}
    for res in root.iter("asset"):
        rid = res.get("id")
        src = res.get("src", "")
        if not src:
            media_rep = res.find("media-rep")
            if media_rep is not None:
                src = media_rep.get("src", "")
        resources[rid] = _resolve_media_path(src)

    # Fase 2: Construir mapa de compound clips
    # Cada <media> con una <sequence> es un compound clip.
    # Guardamos sus segmentos internos (asset-clips del spine)
    # para poder mapear timestamps de ref-clips al archivo correcto.
    compound_map = {}
    for media_elem in root.iter("media"):
        mid = media_elem.get("id")
        sequence = media_elem.find("sequence")
        if sequence is None:
            continue
        spine = sequence.find("spine")
        if spine is None:
            continue

        segments = []
        for inner in spine:
            if inner.tag != "asset-clip":
                continue
            ref = inner.get("ref")
            path = resources.get(ref, "")
            if not path:
                continue
            segments.append(CompoundSegment(
                offset=float(parse_time(inner.get("offset"))),
                duration=float(parse_time(inner.get("duration"))),
                start=float(parse_time(inner.get("start"))),
                media_path=path,
            ))
        if segments:
            compound_map[mid] = segments

    # Fase 3: Extraer clips del timeline principal
    clips = []
    for project in root.iter("project"):
        for spine in project.iter("spine"):
            for child in spine:
                tag = child.tag
                if tag not in ("asset-clip", "ref-clip"):
                    continue

                ref = child.get("ref")
                segments = []

                if tag == "asset-clip":
                    media_path = resources.get(ref, "")
                else:
                    # ref-clip: obtener los segmentos del compound
                    media_path = ""
                    segments = compound_map.get(ref, [])

                clip = ClipInfo(
                    name=child.get("name", ""),
                    offset=parse_time(child.get("offset")),
                    duration=parse_time(child.get("duration")),
                    start=parse_time(child.get("start")),
                    media_path=media_path,
                    clip_type=tag,
                    element=child,
                    compound_segments=segments,
                )
                clips.append(clip)

    return tree, resources, clips
