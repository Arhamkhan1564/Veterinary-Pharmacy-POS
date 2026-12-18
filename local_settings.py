"""Read private configuration from a local file or process environment."""
import json
import os
import sys
from pathlib import Path

ROOT = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
SETTINGS_PATH = Path(os.environ.get("POS_SETTINGS_FILE", ROOT / ".pos-settings.json"))


def _read_settings():
    try:
        data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(data, dict) or not all(isinstance(x, str) for x in data.values()):
        raise ValueError("POS settings must be a JSON object with string values.")
    return data


_settings = _read_settings()


def setting(name, default=""):
    return os.environ.get(name, _settings.get(name, default))


def required(name):
    value = setting(name)
    if not value.strip():
        raise RuntimeError(
            f"Missing {name}. Run python setup_pos.py for a new installation "
            "or restore your private POS settings for an existing shop."
        )
    return value
