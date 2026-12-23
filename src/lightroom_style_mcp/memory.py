"""Memoria permanente de lo aprendido, independiente del catálogo.

Guarda los ajustes e historial de cada foto editada en ~/.lightroom-style-mcp/memoria.db.
Así, aunque vacíes, renombres o cambies de catálogo, el estilo aprendido se conserva.
No guarda imágenes.
"""

from __future__ import annotations

import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import fields

from . import config, cuando
from .catalog import Catalog, Photo
from .categories import Classifier
from .style import PhotoEdit, build_profile_from_edits

_FIELDS = [f.name for f in fields(Photo) if f.name != "settings_raw"]


# Nombre del paso de historial que dejan las ediciones hechas por la IA.
PASO_IA = "Estilo aprendido (MCP)"
_NO_EDICION = re.compile(r"^(import|publi|export)", re.I)


def _solo_ia(steps: list[dict]) -> bool:
    """True si lo último que se hizo en la foto fue la edición de la IA.

    Esas fotos no se aprenden (el estilo se copiaría a sí mismo). Si después la retocas tú, sí cuenta.
    """
    names = [s["nombre"] or "" for s in steps if not _NO_EDICION.match(s["nombre"] or "")]
    return bool(names) and names[-1].startswith(PASO_IA)


def _connect() -> sqlite3.Connection:
    config.HOME.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(config.HOME / "memoria.db"), timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS fotos (global_id TEXT PRIMARY KEY, foto TEXT, ajustes)")
    con.execute(
        "CREATE TABLE IF NOT EXISTS pasos (global_id TEXT, orden INTEGER, nombre, valor, cambio, ajustes, "
        "PRIMARY KEY (global_id, orden))"
    )
    con.execute("CREATE TABLE IF NOT EXISTS luz (global_id TEXT PRIMARY KEY, medidas TEXT)")
    return con


def _keep_previous_profile(catalog: Catalog) -> None:
    """Un perfil hecho con OTRO catálogo, antes de existir la memoria, se guarda como base."""
    base = config.HOME / "perfil_base.json"
    old = config.load_profile()
    if base.exists() or (config.HOME / "memoria.db").exists():
        return
    if old.get("fotos_analizadas") and old.get("catalogo") != catalog.path:
        config._write(base, old)


def remember(catalog: Catalog) -> None:
    """Añade o actualiza las fotos del catálogo actual. Las que ya no están en él se conservan."""
    photos = catalog.photos()
    edited = [p for p in photos if p.has_edits and p.settings]
    histories = catalog.history_all([p.local_id for p in edited])
    edited = [p for p in edited if not _solo_ia(histories.get(p.local_id, []))]
    keep = {p.global_id for p in edited}
    with closing(_connect()) as con, con:
        for p in photos:
            con.execute("DELETE FROM pasos WHERE global_id = ?", (p.global_id,))
            if p.global_id not in keep:  # sigue en el catálogo pero restableciste su edición o solo la editó la IA
                con.execute("DELETE FROM fotos WHERE global_id = ?", (p.global_id,))
        for p in edited:
            data = json.dumps({k: getattr(p, k) for k in _FIELDS}, ensure_ascii=False)
            con.execute("INSERT OR REPLACE INTO fotos VALUES (?, ?, ?)", (p.global_id, data, p.settings_raw))
            con.executemany(
                "INSERT INTO pasos VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (p.global_id, i, s["nombre"], s["valor"], s["cambio"], s["_raw"])
                    for i, s in enumerate(histories.get(p.local_id, []))
                ],
            )


def recall() -> list[PhotoEdit]:
    classifier = Classifier()
    with closing(_connect()) as con:
        steps: dict[str, list[dict]] = {}
        for gid, nombre, valor, cambio, raw in con.execute(
            "SELECT global_id, nombre, valor, cambio, ajustes FROM pasos ORDER BY global_id, orden"
        ):
            steps.setdefault(gid, []).append({"nombre": nombre, "valor": valor, "cambio": cambio, "_raw": raw})
        rows = con.execute("SELECT foto, ajustes FROM fotos").fetchall()
    edits = []
    for data, raw in rows:
        photo = Photo(**json.loads(data), settings_raw=raw)
        cats, source = classifier.classify_photo(photo)
        edits.append(PhotoEdit(photo, steps.get(photo.global_id, []), cats, source))
    return edits


def measure(edits: list[PhotoEdit]) -> dict[str, dict]:
    """Mide los originales de las fotos editadas (una sola vez por foto) y devuelve todas las medidas."""
    with closing(_connect()) as con:
        done = {g: json.loads(m) for g, m in con.execute("SELECT global_id, medidas FROM luz")}
    todo = [e.photo for e in edits if e.photo.global_id not in done]

    def one(p: Photo):
        try:
            return p.global_id, cuando.medir(p)
        except Exception:  # un archivo dañado no debe parar el aprendizaje
            return p.global_id, None

    with ThreadPoolExecutor(4) as ex:
        new = {g: m for g, m in ex.map(one, todo) if m}
    with closing(_connect()) as con, con:
        con.executemany("INSERT OR REPLACE INTO luz VALUES (?, ?)", [(g, json.dumps(m)) for g, m in new.items()])
    return {**done, **new}


def learn(catalog: Catalog, min_photos: int = 3) -> dict:
    """Recuerda el catálogo actual y rehace el perfil con todo lo recordado."""
    _keep_previous_profile(catalog)
    remember(catalog)
    edits = recall()
    profile = build_profile_from_edits(edits, catalog.path, min_photos)
    # Opcional en config.json: "cuando_categorias": ["navidad"] limita qué tipos de sesión se miden.
    solo = config.load_config().get("cuando_categorias")
    grupos = {c: [e for e in edits if c in e.categories] for c in profile["categorias"] if not solo or c in solo}
    luces = measure(list({e.photo.global_id: e for g in grupos.values() for e in g}.values()))
    for cat, grupo in grupos.items():
        profile["categorias"][cat]["cuando"] = cuando.aprender(grupo, luces)
    profile["fotos_en_memoria_por_categoria"] = {
        **{k: v["fotos"] for k, v in profile["categorias"].items()},
        **profile["categorias_con_pocas_fotos"],
    }

    # De la base solo quedan estadísticas, no fotos: no se pueden mezclar con rigor.
    # Cada categoría usa la fuente que tenga más fotos.
    base = config._read(config.HOME / "perfil_base.json")
    if base:
        profile["fotos_en_perfil_base"] = base["fotos_analizadas"]
        for cat, old in base["categorias"].items():
            if old["fotos"] > profile["categorias"].get(cat, {}).get("fotos", 0):
                profile["categorias"][cat] = {**old, "origen": "perfil_base"}
                profile["categorias_con_pocas_fotos"].pop(cat, None)
        if base["fotos_analizadas"] > profile["fotos_analizadas"]:
            profile["general"] = {**base["general"], "origen": "perfil_base"}
    config.save_profile(profile)
    return profile
