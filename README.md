# FCP Silence Cutter

A macOS menu bar app that automatically detects and cuts silences in Final Cut Pro clips.

## Requirements

- macOS
- Python 3.9+
- [ffmpeg](https://ffmpeg.org/) (`brew install ffmpeg`)
- Final Cut Pro (tested with Final Cut Pro Creator Studio)
- Accessibility permissions for the terminal or IDE running the app (System Settings > Privacy & Security > Accessibility)

## Installation

```bash
git clone <repo-url>
cd fcp-silence-cutter
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

```bash
source .venv/bin/activate
python app.py
```

An "SC" icon will appear in the menu bar with the following options:

- **Cortar silencios** — Runs the full flow: exports the timeline, detects silences, generates cuts, and imports back into FCP.
- **Mode: Cortar (blade cuts)** — Splits the clip at silence boundaries without removing anything.
- **Mode: Eliminar silencios** — Splits and removes silent segments.
- **Configuracion...** — Adjust silence threshold and minimum duration.

### Workflow

1. Open your project in Final Cut Pro.
2. Click "Cortar silencios" from the menu bar.
3. The app automatically exports the project's FCPXML.
4. A selector shows clips longer than 30 seconds. Choose which ones to process.
5. ffmpeg analyzes the audio and detects silences.
6. A new FCPXML with the cuts is generated and imported back into FCP, replacing the original project.

### Important notes

- The project must be selected/active in FCP before running.
- The app uses AppleScript to interact with FCP's UI (export/import XML). If FCP's menus change in an update, `fcp_bridge.py` may need adjustments.
- Supports both English and Spanish system languages.
- Compound clips are supported: the app analyzes each internal segment and maps silences correctly.

## Configuration

Settings are stored in `~/.fcp-silence-cutter/config.json`.

| Parameter | Default | Description |
|-----------|---------|-------------|
| `silence_threshold` | -30 | Silence threshold in dB. More negative values (-50) are more permissive. Less negative values (-20) detect more silences. |
| `min_silence_duration` | 0.5 | Minimum duration in seconds for a segment to count as silence. |
| `mode` | `"cut"` | `"cut"` for blade cuts only, `"remove"` to delete silent segments. |

Example `config.json`:

```json
{
  "silence_threshold": -35,
  "min_silence_duration": 0.8,
  "mode": "cut"
}
```

## Project structure

```
fcp-silence-cutter/
├── app.py                  # Menu bar app (entry point)
├── config.py               # Persistent configuration
├── silence_detector.py     # Silence detection via ffmpeg
├── fcpxml_parser.py        # FCPXML parsing (asset-clips and ref-clips)
├── fcpxml_generator.py     # FCPXML generation with cuts applied
├── fcp_bridge.py           # FCP communication via AppleScript
├── requirements.txt        # Python dependencies
└── .gitignore
```

## Limitations

- FCP interaction relies on AppleScript/System Events, which depends on the UI structure. Future FCP versions may require changes to `fcp_bridge.py`.
- Only processes clips longer than 30 seconds (configurable in code).
- When importing the FCPXML, FCP shows a library selection dialog that is handled automatically.
