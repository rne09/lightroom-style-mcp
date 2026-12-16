"""Modo vigilar: vuelve a aprender tu estilo cada vez que Lightroom guarda cambios en el catálogo.

Uso:  lightroom-style-mcp watch [--intervalo 60]

Lightroom ya guarda cada paso de tu historial en el catálogo, así que no se pierde nada aunque
no esté corriendo; este modo solo mantiene el perfil al día mientras editas y te va contando
qué fotos nuevas ha aprendido.
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime

from .catalog import Catalog
from .config import HOME, save_profile
from .style import build_profile

LOG_FILE = HOME / "aprendizaje.log"


def _log(msg: str) -> None:
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    HOME.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _counts(profile: dict) -> dict[str, int]:
    return {k: v["fotos"] for k, v in profile.get("categorias", {}).items()} | profile.get(
        "categorias_con_pocas_fotos", {}
    )


def _learn(catalog: Catalog, previous: dict | None) -> dict:
    profile = build_profile(catalog)
    save_profile(profile)
    now = _counts(profile)
    if previous is None:
        _log(f"Perfil aprendido: {profile['fotos_analizadas']} fotos editadas. Por tipo: {now}")
    else:
        before = _counts(previous)
        changes = {k: now.get(k, 0) - before.get(k, 0) for k in set(now) | set(before)}
        changes = {k: f"{v:+d}" for k, v in changes.items() if v}
        delta = profile["fotos_analizadas"] - previous["fotos_analizadas"]
        detail = f" Nuevas por tipo: {changes}" if changes else ""
        _log(f"Catálogo actualizado -> {profile['fotos_analizadas']} fotos editadas ({delta:+d}).{detail}")
    return profile


def run(interval: int = 60, settle: int = 20) -> None:
    catalog = Catalog()
    _log(f"Vigilando {catalog.path} (revisa cada {interval}s). Ctrl+C para parar.")
    profile = _learn(catalog, None)
    last = catalog._source_stamp()
    while True:
        time.sleep(interval)
        stamp = catalog._source_stamp()
        if stamp == last:
            continue
        # espera a que Lightroom termine de escribir
        time.sleep(settle)
        if catalog._source_stamp() != stamp:
            continue
        last = stamp
        try:
            profile = _learn(catalog, profile)
        except Exception as exc:  # el catálogo puede estar a medio escribir
            _log(f"No pude leer el catálogo esta vez ({exc}); lo intento en la próxima revisión.")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="lightroom-style-mcp watch")
    ap.add_argument("--intervalo", type=int, default=60, help="segundos entre revisiones")
    args = ap.parse_args(argv)
    try:
        run(args.intervalo)
    except KeyboardInterrupt:
        _log("Vigilancia detenida.")
