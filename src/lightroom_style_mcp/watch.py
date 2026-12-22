"""Modo vigilar: vuelve a aprender tu estilo cada vez que Lightroom guarda cambios en el catálogo.

Uso:  lightroom-style-mcp watch [--intervalo 60]

Lightroom ya guarda cada paso de tu historial en el catálogo, así que no se pierde nada aunque
no esté corriendo; este modo solo mantiene el perfil al día mientras editas y te va contando
qué fotos nuevas ha aprendido.
"""

from __future__ import annotations

import argparse
import os
import time
from datetime import datetime

from .catalog import Catalog
from .config import HOME
from .memory import learn

LOG_FILE = HOME / "aprendizaje.log"


def _log(msg: str) -> None:
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    HOME.mkdir(parents=True, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def _counts(profile: dict) -> dict[str, int]:
    return profile["fotos_en_memoria_por_categoria"]


def _learn(catalog: Catalog, previous: dict | None) -> dict:
    profile = learn(catalog)
    now = _counts(profile)
    if previous is None:
        base = profile.get("fotos_en_perfil_base", 0)
        extra = f" (más {base} de un perfil anterior)" if base else ""
        _log(f"En memoria: {profile['fotos_analizadas']} fotos editadas{extra}. Por tipo: {now}")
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
    last = catalog._source_stamp()
    profile = _learn(catalog, None)
    while True:
        time.sleep(interval)
        try:
            if not os.path.exists(catalog.path):
                catalog = Catalog()
                _log(f"El catálogo cambió de nombre o de sitio; ahora vigilo {catalog.path}")
            stamp = catalog._source_stamp()
            if stamp == last:
                continue
            # espera a que Lightroom termine de escribir (sin quedarse esperando para siempre)
            for _ in range(3):
                time.sleep(settle)
                current = catalog._source_stamp()
                if current == stamp:
                    break
                stamp = current
            profile = _learn(catalog, profile)
            last = stamp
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
