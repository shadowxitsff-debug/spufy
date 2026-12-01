# -*- coding: utf-8 -*-
"""
Rutas de datos de la versión portable de Windows.

Cuando el backend corre como `.exe` (PyInstaller), el paquete `data` vive
dentro de la carpeta temporal de extracción y no se puede escribir ahí.
Por eso los JSON, portadas y backups se guardan junto al ejecutable
(o en `%LOCALAPPDATA%\\Spufy` si esa carpeta no es escribible).
"""

from __future__ import annotations

import os
from pathlib import Path

from spufy_config import APP_DIR  # también configura las variables PUFY_*


def _env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    if value:
        return Path(os.path.expandvars(os.path.expanduser(value)))
    return default


DATA_DIR = _env_path("PUFY_DATA_DIR", APP_DIR / "data")
BACKUP_DIR = _env_path("PUFY_BACKUP_DIR", APP_DIR / "backups")
COVERS_DIR = _env_path("PUFY_COVERS_DIR", DATA_DIR / "covers")


def ensure_directories() -> None:
    for folder in (DATA_DIR, BACKUP_DIR, COVERS_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass


ensure_directories()
