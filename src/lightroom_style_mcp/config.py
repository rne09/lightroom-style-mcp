"""Configuración y perfil de estilo, guardados FUERA del repositorio (en ~/.lightroom-style-mcp).

Así tu estilo, tus clientes y tus rutas nunca terminan en GitHub por accidente.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

HOME = Path(os.environ.get("LR_STYLE_HOME", "~/.lightroom-style-mcp")).expanduser()
CONFIG_FILE = HOME / "config.json"
PROFILE_FILE = HOME / "perfil_estilo.json"


def _read(path: Path) -> dict:
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def _write(path: Path, data: dict) -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_config() -> dict:
    return _read(CONFIG_FILE)


def save_config(cfg: dict) -> None:
    _write(CONFIG_FILE, cfg)


def load_profile() -> dict:
    return _read(PROFILE_FILE)


def save_profile(profile: dict) -> None:
    _write(PROFILE_FILE, profile)
