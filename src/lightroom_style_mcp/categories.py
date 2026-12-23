"""Detecta el tipo de sesión de cada foto (XV años, boda, gastronomía, estudio...).

Orden de prioridad:
  1. Asignación manual (set_collection_category) guardada en la configuración.
  2. Nombre del conjunto de colecciones (el "set" de Lightroom), p. ej. "XV años".
  3. Nombre de la colección, p. ej. "Sofía Quinces".
  4. Palabras clave de la foto.
  5. Ruta de la carpeta, p. ej. ".../Trabajos/Quinceaños/...".

Una foto puede tener varias categorías (p. ej. "grado" + "estudio").
Puedes añadir o cambiar palabras en ~/.lightroom-style-mcp/config.json -> "categorias".
"""

from __future__ import annotations

import re
import unicodedata

from .config import load_config

# categoría -> palabras o expresiones (sin tildes, en minúsculas)
DEFAULT_RULES: dict[str, list[str]] = {
    "xv_anos": [r"xv", r"15 ?anos", r"15s", r"quince\w*", r"quinces", r"sweet ?16", r"quinceanera"],
    "boda": [r"bodas?", r"wedding", r"pre ?bodas?", r"novi[oa]s", r"matrimonio", r"pre ?wedding", r"save the date"],
    "baby_shower": [r"baby ?shower", r"gender ?reveal", r"revelacion de genero"],
    "bebe": [r"\d+ ?mes(es)?", r"recien nacid[oa]", r"newborn", r"bebes?", r"smash ?cake"],
    "maternidad": [r"maternidad", r"embarazo", r"maternity"],
    "religioso": [r"bautizos?", r"primera comunion", r"comunion", r"confirmacion"],
    "grado": [r"grados?", r"graduacion", r"graduation", r"promocion"],
    "cumpleanos": [r"cumple\w*", r"birthday"],
    "navidad": [r"navidad\w*", r"naviden\w*", r"christmas"],
    "estudio": [r"estudio", r"studio"],
    "gastronomia": [r"gastronom\w*", r"food", r"comida", r"restaurante?s?", r"platos?", r"menu", r"bebidas?", r"cocteles?"],
    "producto": [r"productos?", r"product", r"catalogo"],
    "retrato": [r"retratos?", r"portrait", r"headshot"],
    "familia": [r"familia\w*", r"family"],
    "evento": [r"eventos?", r"corporativo", r"conferencia"],
}

UNCLASSIFIED = "sin_clasificar"


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("ñ", "n").lower()
    return re.sub(r"[_\-/\\.,&]+", " ", text)


class Classifier:
    def __init__(self):
        cfg = load_config()
        rules = {k: list(v) for k, v in DEFAULT_RULES.items()}
        for cat, words in (cfg.get("categorias") or {}).items():
            rules.setdefault(cat, [])
            rules[cat] = list(dict.fromkeys(rules[cat] + list(words)))
        self.rules = {
            cat: [re.compile(rf"(?<![a-z0-9]){w}(?![a-z0-9])") for w in words] for cat, words in rules.items()
        }
        self.manual = {normalize(k).strip(): v for k, v in (cfg.get("colecciones") or {}).items()}

    def match_text(self, text: str) -> list[str]:
        t = normalize(text)
        return [cat for cat, pats in self.rules.items() if any(p.search(t) for p in pats)]

    def classify(self, collections, collection_sets, keywords, path) -> tuple[list[str], str]:
        """Devuelve (categorías, fuente de la detección)."""
        manual: list[str] = []
        for name in list(collection_sets) + list(collections):
            m = self.manual.get(normalize(name).strip())
            if m:
                manual.extend([m] if isinstance(m, str) else m)
        if manual:
            return list(dict.fromkeys(manual)), "manual"
        for source, texts in (
            ("conjunto", collection_sets),
            ("coleccion", collections),
            ("palabra_clave", keywords),
        ):
            cats: list[str] = []
            for t in texts:
                cats.extend(self.match_text(t))
            if cats:
                return list(dict.fromkeys(cats)), source
        # En la ruta solo miramos las carpetas, no el nombre del archivo.
        folder = path.rsplit("/", 1)[0] if path else ""
        cats = self.match_text(folder)
        if cats:
            return cats, "carpeta"
        return [UNCLASSIFIED], "ninguna"

    def classify_photo(self, photo) -> tuple[list[str], str]:
        return self.classify(photo.collections, photo.collection_sets, photo.keywords, photo.path)


def known_categories() -> list[str]:
    cfg = load_config()
    return sorted(set(DEFAULT_RULES) | set(cfg.get("categorias") or {}))
