# fcp_bridge.py
# Puente de comunicacion con Final Cut Pro via AppleScript.
# Automatiza la exportacion e importacion de archivos FCPXML
# interactuando con la interfaz de FCP a traves de System Events.
#
# NOTA: Esta es la parte mas fragil del sistema. Si Apple cambia
# los nombres de los menus o la estructura de los dialogos en una
# actualizacion de FCP, habra que ajustar los scripts.

import logging
import os
import shutil
import subprocess
import time

# Tiempo maximo de espera para que el archivo exportado aparezca en disco
EXPORT_TIMEOUT = 20  # segundos


def run_applescript(script):
    """Ejecuta un script de AppleScript usando osascript.

    Args:
        script: Codigo AppleScript como string.

    Returns:
        Salida estandar del script.

    Raises:
        RuntimeError: Si el script falla (codigo de retorno != 0).
    """
    result = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        raise RuntimeError(f"Error de AppleScript: {result.stderr.strip()}")
    return result.stdout.strip()


def check_fcp_ready():
    """Verifica que FCP este abierto y tenga un proyecto seleccionado.
    Retorna True si esta listo, False si no.
    Muestra una alerta nativa de macOS si no esta listo."""
    script = '''
    tell application "System Events"
        if not (exists process "Final Cut Pro") then
            display alert "SilenceCutter" message "Final Cut Pro no esta abierto." as warning
            return "not_running"
        end if

        tell process "Final Cut Pro"
            set fileMenu to missing value
            try
                set fileMenu to menu "File" of menu bar 1
            end try
            if fileMenu is missing value then
                try
                    set fileMenu to menu "Archivo" of menu bar 1
                end try
            end if

            set exportItem to missing value
            repeat with itemName in {"Export XML\u2026", "Exportar XML\u2026"}
                try
                    set exportItem to menu item itemName of fileMenu
                    exit repeat
                end try
            end repeat

            if not (enabled of exportItem) then
                display alert "SilenceCutter" message "Exportar XML no esta disponible. Asegurate de tener un proyecto o evento seleccionado en Final Cut Pro." as warning
                return "not_ready"
            end if
        end tell
    end tell
    return "ready"
    '''
    result = run_applescript(script)
    return result == "ready"


def _open_export_dialog():
    """Paso 1: Abre el dialogo de exportar XML en FCP.
    Detecta el idioma automaticamente (EN/ES)."""
    script = '''
    tell application "Final Cut Pro" to activate
    delay 1

    tell application "System Events"
        -- Esperar a que FCP este en primer plano
        repeat 20 times
            if frontmost of process "Final Cut Pro" then exit repeat
            delay 0.2
        end repeat

        tell process "Final Cut Pro"
            -- Detectar idioma y hacer click en el menu
            set fileMenu to missing value
            try
                set fileMenu to menu "File" of menu bar 1
            end try
            if fileMenu is missing value then
                try
                    set fileMenu to menu "Archivo" of menu bar 1
                end try
            end if

            set exportItem to missing value
            repeat with itemName in {"Export XML\u2026", "Exportar XML\u2026"}
                try
                    set exportItem to menu item itemName of fileMenu
                    exit repeat
                end try
            end repeat

            -- Verificar que la opcion esta habilitada antes de hacer click
            if not (enabled of exportItem) then
                error "Exportar XML no esta disponible. Asegurate de tener un proyecto o evento seleccionado en FCP."
            end if

            click exportItem

            -- Esperar a que el dialogo aparezca
            set dialogFound to false
            repeat 50 times
                try
                    if exists window "Exportar XML" then
                        set dialogFound to true
                        exit repeat
                    end if
                end try
                try
                    if exists window "Export XML" then
                        set dialogFound to true
                        exit repeat
                    end if
                end try
                delay 0.2
            end repeat

            if not dialogFound then
                error "No aparecio el dialogo de exportacion"
            end if

            return "ok"
        end tell
    end tell
    '''
    run_applescript(script)


def _fill_and_save(export_name):
    """Paso 2: Rellena el nombre y guarda el archivo.
    Se ejecuta DESPUES de que el dialogo ya este abierto.
    Usa tell window para que los keystrokes vayan al dialogo, no al timeline."""
    script = f'''
    tell application "System Events"
        tell process "Final Cut Pro"
            -- Buscar el dialogo de exportacion (ya abierto)
            set dialogWin to missing value
            try
                set dialogWin to window "Exportar XML"
            end try
            if dialogWin is missing value then
                try
                    set dialogWin to window "Export XML"
                end try
            end if

            -- Asegurar que el dialogo tiene el foco
            tell dialogWin
                -- Hacer click en el campo de nombre para asegurar el foco
                -- El campo de nombre esta en la parte inferior del dialogo
                -- Usamos Tab para navegar al campo correcto si no esta enfocado

                -- Primero intentamos con Cmd+A dentro del dialogo
                -- Esto selecciona el texto del campo de nombre si esta enfocado
            end tell

            -- Darle foco al dialogo explicitamente
            set frontmost to true
            perform action "AXRaise" of dialogWin
            delay 0.3

            -- Usar keystroke dentro del contexto del dialogo
            -- Tab para asegurar que estamos en el campo de nombre
            -- En macOS, el campo de nombre del save dialog se enfoca con Shift+Tab
            -- desde el browser, o simplemente haciendo click

            -- Cmd+Shift+G para ir a carpeta: esto SIEMPRE enfoca el dialogo
            keystroke "g" using {{command down, shift down}}
            delay 1

            -- Escribir la ruta completa con nombre de archivo
            keystroke "/tmp/{export_name}"
            delay 0.3

            -- Enter para confirmar la ruta
            keystroke return
            delay 1.5

            -- Enter para guardar
            keystroke return
            delay 1

            -- Enter por si hay dialogo de reemplazo
            keystroke return
        end tell
    end tell
    '''
    run_applescript(script)


def export_fcpxml():
    """Exporta el FCPXML del proyecto activo en Final Cut Pro.

    Automatiza el flujo en dos pasos:
    1. Abre el dialogo de exportar XML
    2. Rellena el nombre y guarda en /tmp/

    Returns:
        Ruta al archivo Info.fcpxml dentro del bundle .fcpxmld exportado.

    Raises:
        TimeoutError: Si el archivo no aparece en disco dentro del tiempo limite.
    """
    export_name = "fcp_silence_export"
    export_path = f"/tmp/{export_name}.fcpxmld"

    # Eliminar exportacion anterior si existe
    if os.path.isdir(export_path):
        shutil.rmtree(export_path)
    elif os.path.exists(export_path):
        os.remove(export_path)

    # Paso 1: Abrir el dialogo
    logging.info("Abriendo dialogo de exportacion...")
    _open_export_dialog()

    # Paso 2: Rellenar y guardar
    # Pequena pausa para que el dialogo este completamente listo
    time.sleep(0.5)
    logging.info("Rellenando nombre y guardando...")
    _fill_and_save(export_name)

    # Esperar a que el archivo aparezca en disco
    # .fcpxmld es un bundle (directorio). El XML real esta en Info.fcpxml dentro
    fcpxml_file = os.path.join(export_path, "Info.fcpxml")

    for _ in range(EXPORT_TIMEOUT * 2):
        if os.path.exists(fcpxml_file):
            time.sleep(0.5)
            logging.info(f"Exportacion completada: {fcpxml_file}")
            return fcpxml_file
        time.sleep(0.5)

    raise TimeoutError("Timeout en la exportacion FCPXML -- archivo no encontrado en " + fcpxml_file)


def _run_applescript_detached(script):
    """Ejecuta un AppleScript como proceso independiente (no bloqueante).
    Util para evitar problemas de foco cuando se llama desde rumps."""
    subprocess.Popen(
        ["osascript", "-e", script],
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def import_fcpxml(fcpxml_path):
    """Importa un archivo FCPXML en Final Cut Pro.

    Abre el archivo con FCP y maneja los dialogos de importacion
    (Abrir biblioteca + Reemplazar) como procesos independientes.

    Args:
        fcpxml_path: Ruta al archivo .fcpxml a importar.
    """
    abs_path = os.path.abspath(fcpxml_path)

    # Paso 1: Abrir el FCPXML en FCP
    subprocess.run(["open", "-a", "Final Cut Pro Creator Studio", abs_path])

    # Paso 2: Manejar dialogos como proceso independiente
    time.sleep(4)
    _run_applescript_detached('''
    tell application "Final Cut Pro" to activate
    delay 1
    tell application "System Events"
        tell process "Final Cut Pro"
            set frontmost to true
            set libDialog to missing value
            try
                set libDialog to window "Abrir biblioteca"
            end try
            if libDialog is missing value then
                try
                    set libDialog to window "Open Library"
                end try
            end if
            if libDialog is not missing value then
                perform action "AXRaise" of libDialog
                delay 1
                tell libDialog
                    tell table 1 of scroll area 1
                        set selected of row 1 to true
                    end tell
                    delay 0.5
                    keystroke return
                end tell
            end if
        end tell
    end tell
    ''')

    # Paso 3: Manejar dialogo de reemplazo
    time.sleep(6)
    _run_applescript_detached('''
    tell application "Final Cut Pro" to activate
    delay 1
    tell application "System Events"
        tell process "Final Cut Pro"
            set frontmost to true
            set allWins to every window
            repeat with w in allWins
                repeat with btnName in {"Reemplazar", "Replace"}
                    try
                        click button btnName of w
                        return "ok"
                    end try
                end repeat
            end repeat
        end tell
    end tell
    ''')
