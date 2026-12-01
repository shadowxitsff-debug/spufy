# -*- coding: utf-8 -*-
"""
Configuración portable de Spufy para Windows.

Funciona igual ejecutando `python main.py` o el `.exe` generado con
PyInstaller:

  * Lee y escribe `config.json` junto al ejecutable.
  * Si esa carpeta no es escribible (por ejemplo, Program Files), usa
    `%LOCALAPPDATA%\\Spufy`.
  * Exporta las variables `PUFY_*` al entorno antes de importar `data`,
    de modo que el resto del backend no necesita cambios.

No importa nada del paquete `data` para evitar importaciones circulares.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict


def _app_dir() -> Path:
    """Carpeta del .exe (congelado) o del código fuente."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


APP_DIR = _app_dir()


def _is_writable(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".spufy_write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True
    except OSError:
        return False


def _state_dir() -> Path:
    if _is_writable(APP_DIR):
        return APP_DIR
    base = os.environ.get("LOCALAPPDATA") or str(Path.home())
    fallback = Path(base) / "Spufy"
    fallback.mkdir(parents=True, exist_ok=True)
    return fallback


STATE_DIR = _state_dir()
CONFIG_FILE = STATE_DIR / "config.json"

DEFAULT_MUSIC_DIR = Path.home() / "Music"

DEFAULT_CONFIG: Dict[str, Any] = {
    "host": "0.0.0.0",
    "port": 8000,
    # Vacío = %USERPROFILE%\Music. Así el config.json es portable.
    "music_folder": "",
    # Vacío = carpeta "data" junto al ejecutable.
    "data_dir": "",
    "enrich_on_scan": True,
    "lyrics_enabled": True,
    "covers_enabled": True,
    "open_browser": True,
}


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "si", "sí", "on"}


def load_config() -> Dict[str, Any]:
    config = dict(DEFAULT_CONFIG)
    if CONFIG_FILE.exists():
        try:
            loaded = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                config.update({key: value for key, value in loaded.items() if value is not None})
        except (OSError, ValueError):
            pass
    else:
        try:
            CONFIG_FILE.write_text(
                json.dumps(config, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError:
            pass
    return config


CONFIG = load_config()

# No pisamos variables definidas explícitamente por el usuario.
os.environ.setdefault("PUFY_HOST", str(CONFIG["host"]))
os.environ.setdefault("PUFY_PORT", str(CONFIG["port"]))
os.environ.setdefault("PUFY_MUSIC_FOLDER", str(CONFIG["music_folder"]))
os.environ.setdefault("PUFY_DATA_DIR", str(CONFIG["data_dir"]))
os.environ.setdefault(
    "PUFY_ENRICH_ON_SCAN",
    "1" if _as_bool(CONFIG["enrich_on_scan"], True) else "0",
)
os.environ.setdefault(
    "PUFY_LYRICS_ENABLED",
    "1" if _as_bool(CONFIG["lyrics_enabled"], True) else "0",
)
os.environ.setdefault(
    "PUFY_COVERS_ENABLED",
    "1" if _as_bool(CONFIG["covers_enabled"], True) else "0",
)
os.environ.setdefault(
    "PUFY_OPEN_BROWSER",
    "1" if _as_bool(CONFIG["open_browser"], True) else "0",
)


def ensure_music_dir() -> Path:
    configured = Path(os.environ.get("PUFY_MUSIC_FOLDER") or DEFAULT_MUSIC_DIR)
    for folder in (configured, DEFAULT_MUSIC_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        except OSError:
            continue
    return configured
