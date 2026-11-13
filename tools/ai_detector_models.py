"""Local detector locations shared by the installer and inference CLI."""

import os
from pathlib import Path


MODEL_REPOSITORIES = {
    'mini-frida': 'toiletsandpaper/russian-ai-text-detector-mini-frida',
    'modernbert': 'toiletsandpaper/russian-ai-text-detector-modernbert',
}
MODEL_ROOT = Path(__file__).resolve().parents[1] / '.models' / 'ai-detector'


def legacy_model_dir():
    return Path.home() / 'AppData' / 'Local' / 'Temp' / 'codex-ru-detector'


def resolve_model_dir(name, explicit=None):
    if explicit is not None:
        return Path(explicit)
    configured = os.environ.get('THESIS_AI_DETECTOR_DIR') if name == 'mini-frida' else (
        os.environ.get('THESIS_AI_DETECTOR_MODERNBERT_DIR'))
    if configured:
        return Path(configured)
    installed = MODEL_ROOT / name
    if (installed / 'inference.json').is_file():
        return installed
    if name == 'mini-frida' and os.name == 'nt':
        return legacy_model_dir()
    return installed
