"""Lectura del catálogo de Lightroom Classic (.lrcat), siempre en solo lectura y sobre una copia.

El catálogo es una base SQLite. Lightroom lo mantiene abierto y bloqueado mientras trabajas,
así que copiamos el .lrcat (y su -wal con los cambios recientes) a una carpeta temporal
y leemos esa copia. El catálogo original nunca se modifica.
"""

from __future__ import annotations

import glob
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import load_config
from .lua import parse_settings

DEFAULT_SEARCH = [
    "~/Pictures/Lightroom/*.lrcat",
    "~/Pictures/Lightroom*/*.lrcat",
    "~/Pictures/*.lrcat",
    "~/Pictures/**/*.lrcat",
    "~/Documents/**/*.lrcat",
]

# hasDevelopAdjustmentsEx: 1 = editada, 0 = sin editar, -1 = Lightroom aún no lo ha calculado
# (recién importadas). En ese caso cuenta como editada solo si hay pasos tras la importación.
EDITED_SQL = """(d.hasDevelopAdjustmentsEx > 0 OR (d.hasDevelopAdjustmentsEx < 0 AND
    (SELECT count(*) FROM Adobe_libraryImageDevelopHistoryStep h WHERE h.image = d.image) > 1))"""


def find_catalogs() -> list[str]:
    found: list[str] = []
    for pattern in DEFAULT_SEARCH:
        for p in glob.glob(os.path.expanduser(pattern), recursive=True):
            if p.endswith(".lrcat") and p not in found:
                found.append(p)
    return sorted(found, key=lambda p: os.path.getmtime(p), reverse=True)


def resolve_catalog_path() -> str:
    env = os.environ.get("LR_CATALOG")
    if env:
        return os.path.expanduser(env)
    cfg = load_config().get("catalog")
    if cfg:
        return os.path.expanduser(cfg)
    found = find_catalogs()
    if not found:
        raise FileNotFoundError(
            "No encontré ningún catálogo .lrcat. Define la variable LR_CATALOG con la ruta "
            "o usa la herramienta set_catalog_path."
        )
    return found[0]


@dataclass
class Photo:
    local_id: int
    global_id: str
    file_name: str
    path: str
    file_format: str
    capture_time: str | None
    rating: int | None
    pick: int | None
    color_label: str | None
    orientation: str | None = None
    camera: str | None = None
    lens: str | None = None
    iso: float | None = None
    aperture: float | None = None
    shutter: float | None = None
    focal_length: float | None = None
    flash: bool | None = None
    collections: list[str] = field(default_factory=list)
    collection_sets: list[str] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    has_edits: bool = False
    settings_raw: Any = None

    @property
    def settings(self) -> dict:
        if not hasattr(self, "_settings"):
            self._settings = parse_settings(self.settings_raw)
        return self._settings

    def summary(self) -> dict:
        return {
            "local_id": self.local_id,
            "archivo": self.file_name,
            "ruta": self.path,
            "formato": self.file_format,
            "fecha": self.capture_time,
            "camara": self.camera,
            "lente": self.lens,
            "iso": self.iso,
            "apertura": self.aperture,
            "focal": self.focal_length,
            "flash": self.flash,
            "colecciones": self.collections,
            "conjuntos": self.collection_sets,
            "palabras_clave": self.keywords,
            "editada": self.has_edits,
            "estrellas": self.rating,
        }


class Catalog:
    """Acceso de solo lectura a una copia fresca del catálogo."""

    def __init__(self, path: str | None = None):
        self.path = path or resolve_catalog_path()
        if not os.path.exists(self.path):
            raise FileNotFoundError(f"No existe el catálogo: {self.path}")
        # Carpeta propia por proceso: el servidor y el modo vigilar pueden correr a la vez.
        self._tmp = tempfile.TemporaryDirectory(prefix="lightroom-style-mcp-")
        self._tmpdir = Path(self._tmp.name)
        self._copy: Path | None = None
        self._stamp: tuple | None = None

    # ------------------------------------------------------------------ copia
    def _source_stamp(self) -> tuple:
        parts = []
        for suffix in ("", "-wal"):
            p = self.path + suffix
            parts.append(os.path.getmtime(p) if os.path.exists(p) else 0)
            parts.append(os.path.getsize(p) if os.path.exists(p) else 0)
        return tuple(parts)

    def _fresh_copy(self) -> Path:
        stamp = self._source_stamp()
        if self._copy and self._stamp == stamp and self._copy.exists():
            return self._copy
        dest = self._tmpdir / "catalogo.lrcat"
        for suffix in ("-wal", "-shm", ""):
            try:
                (self._tmpdir / f"catalogo.lrcat{suffix}").unlink()
            except FileNotFoundError:
                pass
        shutil.copy2(self.path, dest)
        if os.path.exists(self.path + "-wal"):
            shutil.copy2(self.path + "-wal", str(dest) + "-wal")
        self._copy, self._stamp = dest, stamp
        return dest

    def connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self._fresh_copy()))
        con.row_factory = sqlite3.Row
        return con

    @property
    def previews_dir(self) -> str:
        base = self.path[: -len(".lrcat")]
        return base + " Previews.lrdata"

    # -------------------------------------------------------------- consultas
    def info(self) -> dict:
        with self.connect() as con:
            total = con.execute("SELECT count(*) FROM Adobe_images").fetchone()[0]
            edited = con.execute(
                f"SELECT count(*) FROM Adobe_imageDevelopSettings d WHERE {EDITED_SQL}"
            ).fetchone()[0]
            steps = con.execute("SELECT count(*) FROM Adobe_libraryImageDevelopHistoryStep").fetchone()[0]
            formats = dict(
                con.execute("SELECT fileFormat, count(*) FROM Adobe_images GROUP BY 1").fetchall()
            )
        return {
            "catalogo": self.path,
            "fotos": total,
            "fotos_editadas": edited,
            "pasos_de_historial": steps,
            "formatos": formats,
            "vistas_previas": self.previews_dir if os.path.isdir(self.previews_dir) else None,
        }

    def collections(self) -> list[dict]:
        """Colecciones y conjuntos de colecciones (los 'sets'), con su ruta completa."""
        with self.connect() as con:
            rows = con.execute(
                f"""
                SELECT c.id_local, c.name, c.creationId, c.parent,
                       (SELECT count(*) FROM AgLibraryCollectionImage ci WHERE ci.collection = c.id_local) AS n,
                       (SELECT count(*) FROM AgLibraryCollectionImage ci
                          JOIN Adobe_imageDevelopSettings d ON d.image = ci.image
                         WHERE ci.collection = c.id_local AND {EDITED_SQL}) AS edited
                  FROM AgLibraryCollection c
                """
            ).fetchall()
        by_id = {r["id_local"]: r for r in rows}

        def parents(r) -> list[str]:
            out, p = [], r["parent"]
            while p and p in by_id:
                out.insert(0, by_id[p]["name"])
                p = by_id[p]["parent"]
            return out

        result = []
        for r in rows:
            cid = r["creationId"]
            if cid == "com.adobe.ag.library.group":
                kind = "conjunto"
            elif cid == "com.adobe.ag.library.collection":
                kind = "coleccion"
            elif cid == "com.adobe.ag.library.smart_collection":
                kind = "inteligente"
            else:
                continue
            result.append(
                {
                    "id": r["id_local"],
                    "nombre": r["name"].strip(),
                    "tipo": kind,
                    "conjuntos": parents(r),
                    "fotos": r["n"],
                    "editadas": r["edited"],
                }
            )
        return sorted(result, key=lambda x: (x["conjuntos"], x["nombre"].lower()))

    def photos(
        self,
        edited_only: bool = False,
        local_ids: list[int] | None = None,
        collection: str | None = None,
    ) -> list[Photo]:
        where, params = [], []
        if edited_only:
            where.append(EDITED_SQL)
        if local_ids:
            where.append(f"i.id_local IN ({','.join('?' * len(local_ids))})")
            params.extend(local_ids)
        if collection:
            where.append(
                "i.id_local IN (SELECT ci.image FROM AgLibraryCollectionImage ci "
                "JOIN AgLibraryCollection c ON c.id_local = ci.collection WHERE trim(c.name) = trim(?) COLLATE NOCASE)"
            )
            params.append(collection)
        sql = f"""
            SELECT i.id_local, i.id_global, i.orientation, i.fileFormat, i.captureTime, i.rating, i.pick, i.colorLabels,
                   lf.idx_filename AS file_name, fo.pathFromRoot AS folder, rf.absolutePath AS root,
                   d.text AS settings, {EDITED_SQL} AS has_edits,
                   cam.value AS camera, lens.value AS lens, e.isoSpeedRating AS iso, e.aperture AS aperture,
                   e.shutterSpeed AS shutter, e.focalLength AS focal, e.flashFired AS flash
              FROM Adobe_images i
              JOIN AgLibraryFile lf ON lf.id_local = i.rootFile
              JOIN AgLibraryFolder fo ON fo.id_local = lf.folder
              JOIN AgLibraryRootFolder rf ON rf.id_local = fo.rootFolder
         LEFT JOIN Adobe_imageDevelopSettings d ON d.image = i.id_local
         LEFT JOIN AgHarvestedExifMetadata e ON e.image = i.id_local
         LEFT JOIN AgInternedExifCameraModel cam ON cam.id_local = e.cameraModelRef
         LEFT JOIN AgInternedExifLens lens ON lens.id_local = e.lensRef
             {"WHERE " + " AND ".join(where) if where else ""}
          ORDER BY i.captureTime
        """
        with self.connect() as con:
            rows = con.execute(sql, params).fetchall()
            ids = [r["id_local"] for r in rows]
            coll_map, set_map, kw_map = self._memberships(con, ids)
        photos = []
        for r in rows:
            pid = r["id_local"]
            photos.append(
                Photo(
                    local_id=pid,
                    global_id=r["id_global"],
                    file_name=r["file_name"],
                    path=os.path.join(r["root"] or "", r["folder"] or "", r["file_name"] or ""),
                    file_format=r["fileFormat"],
                    capture_time=r["captureTime"],
                    rating=r["rating"],
                    pick=r["pick"],
                    color_label=r["colorLabels"],
                    orientation=r["orientation"],
                    camera=r["camera"],
                    lens=r["lens"],
                    iso=r["iso"],
                    aperture=r["aperture"],
                    shutter=r["shutter"],
                    focal_length=r["focal"],
                    flash=bool(r["flash"]) if r["flash"] is not None else None,
                    collections=coll_map.get(pid, []),
                    collection_sets=set_map.get(pid, []),
                    keywords=kw_map.get(pid, []),
                    has_edits=bool(r["has_edits"]),
                    settings_raw=r["settings"],
                )
            )
        return photos

    def _memberships(self, con: sqlite3.Connection, ids: list[int]):
        coll_map: dict[int, list[str]] = {}
        set_map: dict[int, list[str]] = {}
        kw_map: dict[int, list[str]] = {}
        if not ids:
            return coll_map, set_map, kw_map
        all_colls = {
            r["id_local"]: (r["name"].strip(), r["parent"], r["creationId"])
            for r in con.execute("SELECT id_local, name, parent, creationId FROM AgLibraryCollection")
        }
        id_set = set(ids)
        for r in con.execute("SELECT image, collection FROM AgLibraryCollectionImage"):
            if r["image"] not in id_set or r["collection"] not in all_colls:
                continue
            name, parent, cid = all_colls[r["collection"]]
            if cid != "com.adobe.ag.library.collection" or name.lower() == "quick collection":
                continue
            coll_map.setdefault(r["image"], []).append(name)
            while parent and parent in all_colls:
                pname, parent, _ = all_colls[parent]
                sets = set_map.setdefault(r["image"], [])
                if pname not in sets:
                    sets.append(pname)
        for r in con.execute(
            "SELECT ki.image, k.name FROM AgLibraryKeywordImage ki JOIN AgLibraryKeyword k ON k.id_local = ki.tag "
            "WHERE k.name IS NOT NULL"
        ):
            if r["image"] in id_set:
                kw_map.setdefault(r["image"], []).append(r["name"])
        return coll_map, set_map, kw_map

    def history(self, local_id: int) -> list[dict]:
        """Pasos del historial de revelado de una foto, en orden, con sus ajustes completos."""
        with self.connect() as con:
            rows = con.execute(
                "SELECT name, dateCreated, valueString, relValueString, text "
                "FROM Adobe_libraryImageDevelopHistoryStep WHERE image = ? ORDER BY dateCreated",
                (local_id,),
            ).fetchall()
        return [
            {
                "nombre": r["name"],
                "fecha": r["dateCreated"],
                "valor": r["valueString"],
                "cambio": r["relValueString"],
                "_raw": r["text"],
            }
            for r in rows
        ]

    def history_all(self, local_ids: list[int]) -> dict[int, list[dict]]:
        """Historial sin decodificar (solo nombres y valores) para muchas fotos a la vez."""
        out: dict[int, list[dict]] = {}
        if not local_ids:
            return out
        id_set = set(local_ids)
        with self.connect() as con:
            for r in con.execute(
                "SELECT image, name, valueString, relValueString, text "
                "FROM Adobe_libraryImageDevelopHistoryStep ORDER BY image, dateCreated"
            ):
                if r["image"] in id_set:
                    out.setdefault(r["image"], []).append(
                        {"nombre": r["name"], "valor": r["valueString"], "cambio": r["relValueString"], "_raw": r["text"]}
                    )
        return out

    def preview_cache_entry(self, local_id: int) -> tuple[str, str] | None:
        db = os.path.join(self.previews_dir, "previews.db")
        if not os.path.exists(db):
            return None
        con = sqlite3.connect(f"file:{db}?mode=ro&immutable=1", uri=True)
        try:
            row = con.execute(
                "SELECT uuid, digest FROM ImageCacheEntry WHERE imageId = ?", (local_id,)
            ).fetchone()
        finally:
            con.close()
        return (row[0], row[1]) if row else None
