# app.py
# Punto de entrada de la aplicacion FCP Silence Cutter.
# Crea una app de barra de menu en macOS usando rumps que permite
# detectar y cortar silencios en clips de Final Cut Pro con un clic.
#
# Flujo principal:
# 1. Exporta el FCPXML del proyecto activo en FCP
# 2. Parsea el XML para encontrar los clips y sus archivos de media
# 3. Analiza el audio de cada clip con ffmpeg para detectar silencios
# 4. Genera un nuevo FCPXML con los cortes aplicados
# 5. Importa el FCPXML resultante de vuelta en FCP

import logging
import os
import threading
import traceback

import rumps

# Configurar logging para mostrar errores en consola
logging.basicConfig(
    level=logging.DEBUG,
    format="[%(asctime)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)

import config
from fcp_bridge import check_fcp_ready, export_fcpxml, import_fcpxml
from fcpxml_generator import apply_silences_to_fcpxml, write_fcpxml
from fcpxml_parser import parse_fcpxml
from silence_detector import detect_silences

# Ruta temporal donde se guarda el FCPXML generado antes de importar en FCP
TEMP_OUTPUT = os.path.join("/tmp", "fcp_silence_output.fcpxml")


class SilenceCutterApp(rumps.App):
    """App de barra de menu para cortar silencios en Final Cut Pro."""

    def __init__(self):
        print(f'{"="*30}\nIniciando SilenceCutter v1.0\n{"="*30}')
        # Inicializar la app con un icono de tijera como titulo en la barra de menu
        super().__init__("SilenceCutter", icon=None, title="SC")
        # Cargar la configuracion del usuario (threshold, duracion, modo)
        self.cfg = config.load()

        # Items del submenu de modo con checkmarks para indicar el modo activo
        self.mode_cut = rumps.MenuItem("Cortar (blade cuts)", callback=self.set_mode_cut)
        self.mode_remove = rumps.MenuItem("Eliminar silencios", callback=self.set_mode_remove)
        self._update_mode_checks()

        # Estructura del menu desplegable
        self.menu = [
            rumps.MenuItem("Cortar silencios", callback=self.run_silence_cut),
            None,  # Separador visual
            "Modo:",
            self.mode_cut,
            self.mode_remove,
            None,  # Separador visual
            rumps.MenuItem("Configuracion...", callback=self.open_config),
        ]

    def _update_mode_checks(self):
        """Actualiza los checkmarks del submenu de modo.
        Solo el modo activo muestra la marca de verificacion."""
        self.mode_cut.state = self.cfg["mode"] == "cut"
        self.mode_remove.state = self.cfg["mode"] == "remove"

    def set_mode_cut(self, _):
        """Cambia al modo 'cortar': hace blade cuts pero no elimina nada."""
        self.cfg["mode"] = "cut"
        config.save(self.cfg)
        self._update_mode_checks()

    def set_mode_remove(self, _):
        """Cambia al modo 'eliminar': corta y elimina los segmentos silenciosos."""
        self.cfg["mode"] = "remove"
        config.save(self.cfg)
        self._update_mode_checks()

    def open_config(self, _):
        """Abre dialogos nativos para que el usuario ajuste la configuracion.
        Se piden dos valores: threshold (dB) y duracion minima de silencio (s)."""

        # Dialogo 1: Threshold de silencio
        threshold = rumps.Window(
            message="Threshold de silencio (dB):",
            title="Configuracion",
            default_text=str(self.cfg["silence_threshold"]),
            ok="Siguiente",
            cancel="Cancelar",
        ).run()

        # Si el usuario cancela, no hacer nada
        if not threshold.clicked:
            return

        # Dialogo 2: Duracion minima
        min_dur = rumps.Window(
            message="Duracion minima de silencio (segundos):",
            title="Configuracion",
            default_text=str(self.cfg["min_silence_duration"]),
            ok="Guardar",
            cancel="Cancelar",
        ).run()

        if not min_dur.clicked:
            return

        # Validar que los valores sean numericos y guardar
        try:
            self.cfg["silence_threshold"] = float(threshold.text)
            self.cfg["min_silence_duration"] = float(min_dur.text)
            config.save(self.cfg)
            rumps.notification("SilenceCutter", "Configuracion guardada", "")
        except ValueError:
            rumps.notification("SilenceCutter", "Error", "Valores invalidos")

    def run_silence_cut(self, _):
        """Callback del boton principal. Lanza todo en un hilo separado
        para no bloquear la interaccion con FCP."""
        thread = threading.Thread(target=self._export_and_select, daemon=True)
        thread.start()

    def _export_and_select(self):
        """Exporta el FCPXML, parsea los clips, y muestra el selector.
        Se ejecuta en un hilo de fondo para no interferir con el AppleScript."""
        try:
            # Paso 0: Verificar que FCP esta listo (muestra alerta nativa si no)
            if not check_fcp_ready():
                logging.info("FCP no esta listo, abortando.")
                return

            # Paso 1: Exportar el FCPXML del proyecto activo en FCP
            logging.info("Exportando FCPXML...")
            rumps.notification("SilenceCutter", "Exportando FCPXML...", "")
            xml_path = export_fcpxml()
            logging.info(f"FCPXML exportado en: {xml_path}")

            # Paso 2: Parsear el FCPXML para obtener los clips
            logging.info("Parseando FCPXML...")
            tree, resources, clips = parse_fcpxml(xml_path)
            logging.info(f"Clips encontrados: {len(clips)}")
            for c in clips:
                logging.debug(f"  Clip: {c.name} | media: {c.media_path}")

            if not clips:
                rumps.notification("SilenceCutter", "Sin clips", "No se encontraron clips en el timeline.")
                return

            # Filtrar clips que duren mas de 30 segundos
            MIN_CLIP_DURATION = 30  # segundos
            long_clips = [(i, c) for i, c in enumerate(clips) if float(c.duration) > MIN_CLIP_DURATION]

            if not long_clips:
                rumps.notification("SilenceCutter", "Sin clips", f"No hay clips de mas de {MIN_CLIP_DURATION}s en el timeline.")
                return

            logging.info(f"Clips >30s: {len(long_clips)} de {len(clips)} totales")

            # Paso 3: Mostrar dialogo nativo para que el usuario elija clips
            # Se usa 'choose from list' de AppleScript porque funciona desde cualquier hilo
            # (rumps.Window solo funciona desde el hilo principal)
            clip_labels = [f"{c.name} ({float(c.duration):.1f}s)" for i, c in long_clips]
            items_str = ", ".join(f'"{label}"' for label in clip_labels)
            choose_script = f'''
            choose from list {{{items_str}}} \
                with title "SilenceCutter" \
                with prompt "Selecciona los clips a procesar:" \
                OK button name "Procesar" \
                cancel button name "Cancelar" \
                with multiple selections allowed
            '''
            import subprocess
            result = subprocess.run(
                ["osascript", "-e", choose_script],
                capture_output=True, text=True
            )

            if result.returncode != 0 or result.stdout.strip() == "false":
                logging.info("Seleccion cancelada por el usuario.")
                return

            # Mapear las selecciones de vuelta a indices reales
            chosen_labels = [s.strip() for s in result.stdout.strip().split(", ")]
            selected_indices = []
            for chosen in chosen_labels:
                for idx, (i, c) in enumerate(long_clips):
                    if clip_labels[idx] == chosen:
                        selected_indices.append(i)
                        break

            if not selected_indices:
                rumps.notification("SilenceCutter", "Error", "No se selecciono ningun clip valido")
                return

            selected_names = [clips[i].name for i in selected_indices]
            logging.info(f"Clips seleccionados: {selected_names}")

            # Continuar con el procesamiento en este mismo hilo
            self._process(xml_path, tree, clips, selected_indices)

        except Exception as e:
            logging.error(f"Error: {e}")
            logging.error(traceback.format_exc())
            rumps.notification("SilenceCutter", "Error", str(e))

    def _process(self, xml_path, tree, clips, selected_indices):
        """Proceso principal de deteccion y corte de silencios.
        Se ejecuta en un hilo de fondo y notifica al usuario en cada paso."""
        try:
            rumps.notification("SilenceCutter", "Analizando audio...", "")

            # Detectar silencios solo en los clips seleccionados
            silences_by_clip = {}
            total_clips = len(selected_indices)
            for ci, i in enumerate(selected_indices, 1):
                clip = clips[i]
                logging.info(f"[{ci}/{total_clips}] Procesando clip '{clip.name}' ({float(clip.duration):.1f}s)")
                logging.info(f"  Tipo: {clip.clip_type}")

                clip_start_sec = float(clip.start)
                clip_dur_sec = float(clip.duration)
                all_silences = []

                if clip.clip_type == "ref-clip" and clip.compound_segments:
                    # Compound clip: mapear el rango del ref-clip a los segmentos internos
                    # El start/duration del ref-clip son relativos al compound.
                    # Cada segmento tiene su propio offset en el compound y su propio media.
                    logging.info(f"  Compound clip con {len(clip.compound_segments)} segmentos internos")
                    ref_start = clip_start_sec
                    ref_end = clip_start_sec + clip_dur_sec

                    for seg in clip.compound_segments:
                        seg_start_in_compound = seg.offset
                        seg_end_in_compound = seg.offset + seg.duration

                        # Ver si este segmento se solapa con el rango del ref-clip
                        overlap_start = max(ref_start, seg_start_in_compound)
                        overlap_end = min(ref_end, seg_end_in_compound)
                        if overlap_start >= overlap_end:
                            continue

                        # Calcular el tramo a analizar en el archivo de media del segmento
                        # offset_in_seg: cuanto avanzar dentro del segmento
                        # NOTA: seg.start es un timecode absoluto de FCP, no un offset real.
                        # El archivo de media siempre empieza en 0s, asi que el seek
                        # es simplemente el offset dentro del segmento.
                        offset_in_seg = overlap_start - seg_start_in_compound
                        media_seek = offset_in_seg
                        media_dur = overlap_end - overlap_start

                        logging.info(f"  Segmento: {seg.media_path}")
                        logging.info(f"    Tramo en compound: {overlap_start:.1f}s - {overlap_end:.1f}s")
                        logging.info(f"    Tramo en media: {media_seek:.1f}s - {media_seek + media_dur:.1f}s ({media_dur:.1f}s)")

                        if not os.path.exists(seg.media_path):
                            logging.warning(f"    Archivo NO EXISTE, saltando")
                            continue

                        silences = detect_silences(
                            seg.media_path,
                            threshold_db=self.cfg["silence_threshold"],
                            min_duration=self.cfg["min_silence_duration"],
                            seek_start=media_seek,
                            seek_duration=media_dur,
                        )

                        # Convertir timestamps: de media a compound-relativo
                        # s_start/s_end son posiciones en el archivo de media (desde 0)
                        # Necesitamos convertir a posiciones en el compound
                        for s_start, s_end in silences:
                            compound_start = seg_start_in_compound + s_start
                            compound_end = seg_start_in_compound + s_end
                            all_silences.append((compound_start, compound_end))

                        logging.info(f"    {len(silences)} silencios en este segmento")

                else:
                    # Asset-clip directo: analizar el archivo de media
                    logging.info(f"  Media: {clip.media_path}")
                    if not clip.media_path:
                        logging.warning(f"  SIN RUTA de media, saltando")
                        continue
                    if not os.path.exists(clip.media_path):
                        logging.warning(f"  Archivo NO EXISTE: {clip.media_path}")
                        continue

                    logging.info(f"  Analizando tramo: {clip_start_sec:.1f}s - {clip_start_sec + clip_dur_sec:.1f}s ({clip_dur_sec:.1f}s)")
                    all_silences = detect_silences(
                        clip.media_path,
                        threshold_db=self.cfg["silence_threshold"],
                        min_duration=self.cfg["min_silence_duration"],
                        seek_start=clip_start_sec,
                        seek_duration=clip_dur_sec,
                    )

                if all_silences:
                    logging.info(f"  Total: {len(all_silences)} silencios detectados")
                    for si, (s_start, s_end) in enumerate(all_silences[:5]):
                        logging.debug(f"    Silencio {si+1}: {s_start:.2f}s - {s_end:.2f}s ({s_end - s_start:.2f}s)")
                    if len(all_silences) > 5:
                        logging.debug(f"    ... y {len(all_silences) - 5} mas")
                    silences_by_clip[i] = all_silences
                else:
                    logging.info(f"  Sin silencios detectados")

            if not silences_by_clip:
                rumps.notification("SilenceCutter", "Sin silencios", "No se detectaron silencios con el threshold actual.")
                return

            # Generar el nuevo FCPXML con los cortes aplicados
            total_silences = sum(len(s) for s in silences_by_clip.values())
            rumps.notification("SilenceCutter", "Generando cortes...", f"{total_silences} silencios detectados")

            new_tree = apply_silences_to_fcpxml(tree, clips, silences_by_clip, mode=self.cfg["mode"])
            write_fcpxml(new_tree, TEMP_OUTPUT)
            logging.info(f"FCPXML generado en: {TEMP_OUTPUT}")

            # Importar el FCPXML resultante en FCP
            rumps.notification("SilenceCutter", "Importando en FCP...", "")
            import_fcpxml(TEMP_OUTPUT)

            # Notificacion final con resumen
            mode_label = "cortados" if self.cfg["mode"] == "cut" else "eliminados"
            rumps.notification("SilenceCutter", "Listo", f"{total_silences} silencios {mode_label}.")

        except Exception as e:
            logging.error(f"Error: {e}")
            logging.error(traceback.format_exc())
            rumps.notification("SilenceCutter", "Error", str(e))


if __name__ == "__main__":
    SilenceCutterApp().run()
