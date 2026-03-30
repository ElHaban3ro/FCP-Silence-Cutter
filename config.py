# config.py
# Modulo de configuracion persistente.
# Guarda y carga las preferencias del usuario en ~/.fcp-silence-cutter/config.json

import json
import os

# Directorio y archivo donde se persiste la configuracion
CONFIG_DIR = os.path.expanduser("~/.fcp-silence-cutter")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

# Valores por defecto si no existe configuracion previa
DEFAULTS = {
    "silence_threshold": -30,      # Umbral de silencio en decibelios (dB)
    "min_silence_duration": 0.5,   # Duracion minima de un silencio para considerarlo (segundos)
    "mode": "cut",                 # Modo de operacion: "cut" (blade cuts) o "remove" (eliminar silencios)
}


def load():
    """Carga la configuracion desde disco.
    Si existe el archivo, mezcla los valores guardados con los defaults
    para garantizar que siempre existan todas las claves.
    Si no existe, devuelve una copia de los defaults."""
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH) as f:
            saved = json.load(f)
        # Los defaults actuan como base; los valores guardados los sobreescriben
        return {**DEFAULTS, **saved}
    return dict(DEFAULTS)


def save(cfg):
    """Guarda la configuracion en disco.
    Crea el directorio si no existe."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)
