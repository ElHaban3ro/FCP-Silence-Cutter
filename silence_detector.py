# silence_detector.py
# Deteccion de silencios en archivos de audio/video usando ffmpeg.
# Utiliza el filtro "silencedetect" de ffmpeg, que analiza la forma de onda
# y reporta los tramos donde el volumen cae por debajo de un umbral.

import logging
import re
import subprocess


def detect_silences(media_path, threshold_db=-30, min_duration=0.5,
                    seek_start=None, seek_duration=None):
    """Detecta silencios en un archivo de media usando ffmpeg.

    Ejecuta ffmpeg con el filtro silencedetect y parsea su salida
    para extraer los timestamps de inicio y fin de cada silencio.

    Args:
        media_path: Ruta absoluta al archivo de audio o video.
        threshold_db: Umbral de volumen en dB. Todo lo que este por debajo
                      se considera silencio. Ej: -30 es bastante sensible,
                      -50 es mas permisivo.
        min_duration: Duracion minima en segundos para que un tramo silencioso
                      cuente como silencio. Evita detectar pausas muy cortas.
        seek_start: Segundo desde el que empezar a analizar (para no procesar
                    todo el archivo). Corresponde al -ss de ffmpeg.
        seek_duration: Duracion en segundos a analizar desde seek_start.
                       Corresponde al -t de ffmpeg.

    Returns:
        Lista de tuplas (inicio, fin) en segundos con los rangos de silencio.
        Los timestamps son relativos al inicio del archivo original,
        no al seek_start.
    """
    # Construir comando ffmpeg
    # -ss y -t limitan el tramo a analizar (mucho mas rapido en archivos largos)
    cmd = ["ffmpeg"]
    if seek_start is not None:
        cmd += ["-ss", str(seek_start)]
    cmd += ["-i", media_path]
    if seek_duration is not None:
        cmd += ["-t", str(seek_duration)]
    cmd += [
        "-vn",  # Ignorar video, solo procesar audio (mucho mas rapido)
        "-af", f"silencedetect=noise={threshold_db}dB:d={min_duration}",
        "-f", "null", "-"
    ]

    logging.debug(f"  ffmpeg cmd: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=True, text=True)

    # ffmpeg escribe la info de silencios en stderr, no en stdout
    output = result.stderr

    # Extraer timestamps con regex del output de ffmpeg
    # Formato: "silence_start: 1.234" y "silence_end: 5.678 | silence_duration: 4.444"
    starts = re.findall(r"silence_start: ([\d.]+)", output)
    ends = re.findall(r"silence_end: ([\d.]+)", output)

    # Emparejar cada inicio con su fin correspondiente
    # Los timestamps de ffmpeg son relativos al punto de seek (-ss),
    # asi que hay que sumar seek_start para obtener tiempos absolutos
    offset = seek_start if seek_start is not None else 0
    silences = []
    for i, start in enumerate(starts):
        end = ends[i] if i < len(ends) else None
        if end is not None:
            silences.append((float(start) + offset, float(end) + offset))

    logging.debug(f"  ffmpeg termino: {len(silences)} silencios encontrados")
    return silences
