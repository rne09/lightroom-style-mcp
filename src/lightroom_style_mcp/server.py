"""Servidor MCP: aprende tu estilo de edición en Lightroom Classic y ayuda a editar como tú."""

from __future__ import annotations

import json
import os
from typing import Any

from mcp.server.mcpserver import Image, MCPServer

from . import cuando, previews
from .catalog import Catalog, find_catalogs
from .categories import UNCLASSIFIED, Classifier, known_categories
from .config import PROFILE_FILE, load_config, load_profile, save_config
from .memory import PASO_IA, learn, solo_ia
from .style import PARAMS, compare, corrections, default_category, describe_settings, make_photo_edit, suggest

# Regla de edición: el estilo aprendido orienta, pero manda lo que se ve en cada foto.
MIRAR_ANTES = (
    "Mira la foto antes de tocarla y decide qué le falta. El fotógrafo cuida la luz en cámara: muchas fotos "
    "solo necesitan uno o dos retoques cortos (luz, sombras o contraste) y otras un poco más. Parte de cero y "
    "aplica solo lo que la foto pida; los valores típicos son una referencia, no una receta para todas. "
    "Cumple 'reglas_del_fotografo' si las hay y parte de 'guia_deducida' para esa escena. Compárala con las que ya editó de la misma escena y respeta la luz buscada (retratos oscuros, luces de color)."
)

REVISAR = (
    "Vuelve a mirar la foto ya editada: ¿la cara tiene luz?, ¿hay negros puros o blancos quemados?, ¿lo blanco se ve gris por bajar demasiado las iluminaciones?, ¿la piel quedó "
    "rosada o verdosa?, ¿el cabello perdió fuerza?, ¿se cortaron los pies o queda algo que distraiga? "
)

mcp = MCPServer(
    "lightroom-style",
    instructions=(
        "Aprende el estilo de edición del fotógrafo leyendo su catálogo de Lightroom Classic "
        "(solo lectura) y sugiere ajustes con ese estilo. Flujo recomendado: catalog_info -> "
        "list_sessions (revisar categorías) -> learn_style -> get_style. Para editar una foto: "
        "suggest_edit(local_id), que devuelve la foto original y tu referencia de estilo; elige solo los "
        "ajustes que necesite y aplícalos con apply_develop_settings del MCP lightroom-classic, si está "
        "instalado. " + MIRAR_ANTES + " Después de editar, revisa siempre el resultado con review_edit. view_photo muestra la foto (editada u original) sin capturas. "
        "Los local_id son los mismos que usa el MCP lightroom-classic."
    ),
)

_catalog: Catalog | None = None


def cat() -> Catalog:
    global _catalog
    if _catalog is None or not os.path.exists(_catalog.path):  # p. ej. catálogo renombrado
        _catalog = Catalog()
    return _catalog


def _json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1, default=str)


def _profile() -> dict:
    prof = load_profile()
    if not prof:
        raise ValueError("Todavía no hay perfil de estilo. Ejecuta primero la herramienta learn_style.")
    return prof


# ---------------------------------------------------------------- catálogo
@mcp.tool()
def catalog_info() -> str:
    """Muestra qué catálogo se está leyendo, cuántas fotos tiene y cuántas están editadas.
    También lista otros catálogos encontrados en la Mac."""
    info = cat().info()
    info["otros_catalogos_encontrados"] = [c for c in find_catalogs() if c != cat().path]
    info["perfil_guardado"] = str(PROFILE_FILE) if PROFILE_FILE.exists() else None
    return _json(info)


@mcp.tool()
def set_catalog_path(path: str) -> str:
    """Elige qué catálogo .lrcat usar (se recuerda para la próxima vez)."""
    global _catalog
    path = os.path.expanduser(path)
    if not path.endswith(".lrcat") or not os.path.exists(path):
        return f"No encontré un catálogo .lrcat en: {path}"
    cfg = load_config()
    cfg["catalog"] = path
    save_config(cfg)
    _catalog = Catalog(path)
    return _json(_catalog.info())


# ---------------------------------------------------------------- sesiones
@mcp.tool()
def list_sessions(include_empty: bool = False) -> str:
    """Lista las colecciones y conjuntos de colecciones (sets) con el tipo de sesión detectado
    (xv_anos, boda, estudio, gastronomia...). Úsalo para revisar que la clasificación sea correcta."""
    classifier = Classifier()
    out = []
    for c in cat().collections():
        if c["tipo"] == "inteligente" or (not include_empty and c["tipo"] == "coleccion" and c["fotos"] == 0):
            continue
        if c["tipo"] == "conjunto":
            cats = classifier.match_text(c["nombre"])
            source = "conjunto"
        else:
            cats, source = classifier.classify([c["nombre"]], c["conjuntos"], [], "")
        c["categorias"] = cats
        c["detectado_por"] = source
        out.append(c)
    return _json(
        {
            "sesiones": out,
            "categorias_disponibles": known_categories(),
            "consejo": "Si una sesión sale como sin_clasificar o mal, usa set_collection_category.",
        }
    )


@mcp.tool()
def set_collection_category(collection: str, category: str) -> str:
    """Asigna a mano el tipo de sesión de una colección o conjunto.
    Ej.: collection='Marca X', category='producto'. Usa category='' para quitar la asignación.
    Puedes crear categorías nuevas con cualquier nombre (p. ej. 'sesion_pareja')."""
    cfg = load_config()
    cols = cfg.setdefault("colecciones", {})
    if category:
        cols[collection.strip()] = category.strip().lower().replace(" ", "_")
    else:
        cols.pop(collection.strip(), None)
    save_config(cfg)
    return f"Listo: '{collection}' -> '{category or '(automático)'}'. Vuelve a ejecutar learn_style para actualizar el perfil."


@mcp.tool()
def add_category_keywords(category: str, words: list[str]) -> str:
    """Enseña palabras nuevas para reconocer una categoría en nombres de colecciones, palabras clave o carpetas.
    Ej.: category='xv_anos', words=['quinceañera', 'mis xv']."""
    cfg = load_config()
    cats = cfg.setdefault("categorias", {})
    from .categories import normalize
    import re as _re

    current = cats.setdefault(category, [])
    for w in words:
        pat = _re.escape(normalize(w).strip()).replace(r"\ ", " ?")
        if pat not in current:
            current.append(pat)
    save_config(cfg)
    return f"Categoría '{category}' ahora reconoce además: {words}"


@mcp.tool()
def find_photos(
    collection: str | None = None,
    category: str | None = None,
    edited_only: bool = True,
    limit: int = 50,
) -> str:
    """Busca fotos del catálogo por colección o por tipo de sesión. Devuelve local_id, archivo y categoría."""
    classifier = Classifier()
    rows = []
    for p in cat().photos(edited_only=edited_only, collection=collection):
        cats, _ = classifier.classify_photo(p)
        if category and category not in cats:
            continue
        rows.append(
            {
                "local_id": p.local_id,
                "archivo": p.file_name,
                "colecciones": p.collections,
                "categorias": cats,
                "editada": p.has_edits,
                "iso": p.iso,
                "fecha": p.capture_time,
            }
        )
    return _json({"total": len(rows), "fotos": rows[:limit]})


# ---------------------------------------------------------------- estilo
@mcp.tool()
def learn_style(min_photos: int = 3) -> str:
    """Analiza TODAS las fotos editadas del catálogo y guarda tu perfil de estilo por tipo de sesión:
    balance de blancos según la luz, exposición, contraste, altas luces/sombras, HSL, gradación de color,
    máscaras que usas y en qué orden trabajas. Ejecútalo de nuevo cuando edites más fotos."""
    prof = learn(cat(), min_photos=min_photos)
    resumen = {
        "fotos_analizadas": prof["fotos_analizadas"],
        "fotos_en_perfil_base": prof.get("fotos_en_perfil_base", 0),
        "categorias_aprendidas": {k: v["fotos"] for k, v in prof["categorias"].items()},
        "categorias_con_pocas_fotos": prof["categorias_con_pocas_fotos"],
        "guardado_en": str(PROFILE_FILE),
        "siguiente_paso": "Usa get_style para ver tu estilo de una categoría.",
    }
    return _json(resumen)


def _compact(prof: dict) -> dict:
    """Versión corta y legible de un perfil de categoría."""
    ajustes = {}
    for sdk, e in prof.get("ajustes", {}).items():
        f = e["final"]
        if f.get("uso_pct", 100) < 20:
            continue
        item = {"mediana": f["mediana"], "rango": [f["p25"], f["p75"]]}
        if "uso_pct" in f:
            item["uso_pct"] = f["uso_pct"]
        d = e.get("cambio_desde_importacion")
        if d and sdk in ("Temperature", "Exposure", "Tint"):
            item["cambio_tipico"] = d["mediana"]
        ajustes.setdefault(e["grupo"], {})[sdk] = item
    out = {k: v for k, v in prof.items() if k not in ("ajustes", "flujo_de_trabajo", "mascaras")}
    out["ajustes"] = ajustes
    out["flujo_de_trabajo"] = [f"{s['paso']} ({s['fotos_pct']}%)" for s in prof.get("flujo_de_trabajo", [])][:20]
    out["mascaras"] = {
        k: {
            "fotos_pct": v["fotos_pct"],
            "ajustes": {p: s["mediana"] for p, s in v["ajustes_locales"].items() if s},
        }
        for k, v in list(prof.get("mascaras", {}).items())[:8]
    }
    return out


@mcp.tool()
def get_style(category: str | None = None, full: bool = False) -> str:
    """Muestra tu estilo aprendido. Sin categoría: resumen general y lista de categorías.
    Con categoría (p. ej. 'xv_anos', 'boda', 'estudio'): cómo editas ese tipo de sesión.
    full=True devuelve todas las estadísticas."""
    prof = _profile()
    if category:
        data = prof["categorias"].get(category)
        if not data:
            return _json(
                {
                    "error": f"No hay suficientes fotos de '{category}'.",
                    "categorias_aprendidas": list(prof["categorias"]),
                    "con_pocas_fotos": prof.get("categorias_con_pocas_fotos"),
                }
            )
        return _json({**(data if full else _compact(data)), **_reglas(category)})
    general = prof["general"] if full else _compact(prof["general"])
    return _json(
        {
            "creado": prof.get("creado"),
            "fotos_analizadas": prof.get("fotos_analizadas"),
            "categorias": {k: v["fotos"] for k, v in prof["categorias"].items()},
            "colecciones_por_categoria": prof.get("colecciones_por_categoria"),
            "general": general,
        }
    )


# ---------------------------------------------------------------- fotos
@mcp.tool()
def get_photo_edit(local_id: int, include_history: bool = True) -> str:
    """Cómo está editada una foto: ajustes, máscaras y la lista de pasos del historial en orden."""
    e = make_photo_edit(cat(), local_id)
    data = {
        "foto": e.photo.summary(),
        "categorias": e.categories,
        "detectado_por": e.source,
        "temperatura_original_K": e.as_shot_temp,
        "ajustes": describe_settings(e.final),
    }
    if include_history:
        data["historial"] = [
            {k: v for k, v in s.items() if k != "_raw" and v not in (None, "")} for s in e.steps
        ]
    return _json(data)


@mcp.tool()
def view_photo(local_id: int, version: str = "editada", max_side: int = 1200) -> list:
    """Muestra la foto sin capturas de pantalla.
    version='editada' usa la vista previa que Lightroom ya renderizó (con tu edición);
    version='original' extrae el JPEG incrustado del RAW (como salió de la cámara);
    version='ambas' devuelve las dos para comparar antes/después."""
    c = cat()
    photo = c.photos(local_ids=[local_id])
    if not photo:
        return [f"No encontré la foto {local_id}"]
    p = photo[0]
    out: list = []
    if version in ("editada", "ambas"):
        path = previews.edited_preview_path(c, local_id)
        if path:
            img = previews.load_image(path, p.orientation)
            out.append(f"EDITADA ({p.file_name}) — vista previa de Lightroom. Puede estar desactualizada si "
                       "Lightroom aún no la regeneró.")
            out.append(Image(data=previews.to_jpeg_bytes(img, max_side), format="jpeg"))
        else:
            out.append("No hay vista previa renderizada para esta foto. Ábrela en Lightroom (Biblioteca) para que la genere.")
    if version in ("original", "ambas"):
        img = previews.embedded_jpeg(p.path)
        if img is not None:
            img = previews.orient(img, p.orientation)
            out.append(f"ORIGINAL ({p.file_name}) — JPEG incrustado de la cámara.")
            out.append(Image(data=previews.to_jpeg_bytes(img, max_side), format="jpeg"))
        else:
            out.append(f"No pude leer el original en {p.path} (¿disco externo desconectado?).")
    return out


@mcp.tool()
def analyze_photo(local_id: int) -> str:
    """Mide la foto con números: brillo, contraste, histograma, negros/blancos recortados y dominante de color.
    Compara el original de cámara con la versión editada si ambos están disponibles."""
    c = cat()
    photo = c.photos(local_ids=[local_id])
    if not photo:
        return f"No encontré la foto {local_id}"
    p = photo[0]
    data: dict[str, Any] = {"archivo": p.file_name}
    path = previews.edited_preview_path(c, local_id)
    if path:
        data["editada"] = previews.image_stats(previews.load_image(path, p.orientation))
    orig = previews.embedded_jpeg(p.path)
    if orig is not None:
        data["original"] = previews.image_stats(orig)
    if len(data) == 1:
        data["aviso"] = "No hay vista previa ni original accesible."
    return _json(data)


def _reglas(category: str | None) -> dict:
    """Lo que dijo el fotógrafo (pesa más que los promedios) y lo que la IA dedujo de sus fotos."""
    out: dict = {"reglas_del_fotografo": [], "guia_deducida": []}
    for x in load_config().get("reglas", []):
        if x.get("categoria") in (None, category):
            out["guia_deducida" if x.get("deducida") else "reglas_del_fotografo"].append(x["regla"])
    return out


@mcp.tool()
def save_rule(rule: str, category: str | None = None, deduced: bool = False) -> str:
    """Guarda una regla que el fotógrafo explica con sus palabras (p. ej. 'si subo las sombras, recupero el
    cabello con una máscara'). suggest_edit la muestra en cada foto. Sin category vale para todas las sesiones.
    deduced=True es para lo que deduce la IA mirando sus ediciones: se guarda aparte, no como palabras suyas."""
    cfg = load_config()
    reglas = cfg.setdefault("reglas", [])
    nueva = {"regla": rule.strip(), "categoria": category, **({"deducida": True} if deduced else {})}
    if nueva["regla"] and nueva not in reglas:
        reglas.append(nueva)
        save_config(cfg)
    return _json({"reglas": reglas})


@mcp.tool()
def suggest_edit(local_id: int | None = None, category: str | None = None) -> list:
    """Referencia de revelado con TU estilo, junto a la foto original para que la mires antes de decidir.
    'ajustes' son tus valores típicos: NO los apliques todos; elige solo los que la foto necesite y con la
    fuerza que pida. Usa los nombres de apply_develop_settings del MCP lightroom-classic."""
    prof = _profile()
    edit = make_photo_edit(cat(), local_id) if local_id else None
    if edit and not category:
        category = default_category(edit)
    result = suggest(prof, category, edit)
    if edit:
        reglas = (prof["categorias"].get(category) or {}).get("cuando") or {}
        luz = cuando.medir(edit.photo) if reglas else None
        if luz:
            valores, usos = cuando.aplicar(reglas, luz)
            if result["modo"] == "ajustes_fijos":
                for sdk, v in valores.items():
                    result["ajustes"][sdk] = round(v, 2) if sdk == "Exposure" else round(v)
                    result["por_que"][sdk] = "según esta foto: " + reglas["valores"][sdk]["explicacion"]
                for sdk, usar in usos.items():
                    if not usar and sdk in result["ajustes"]:
                        result["ajustes"][sdk] = next(d for n, d, _ in PARAMS.values() if n == sdk)
                        result["por_que"][sdk] = "en fotos así no lo usas"
            result["decisiones_para_esta_foto"] = {
                n: {"usar": usar, "por_que": reglas["decisiones"][n]["explicacion"],
                    "acierto_pct": reglas["decisiones"][n]["acierto_pct"]} for n, usar in usos.items()
            }
        result["foto"] = {"local_id": local_id, "archivo": edit.photo.file_name, "categorias": edit.categories}
        result["temperatura_original_K"] = edit.as_shot_temp
    # Lightroom solo aplica los nombres del catálogo (Exposure2012, no Exposure)
    nombres = {sdk: key for key, (sdk, _, _) in PARAMS.items()}
    result["ajustes"] = {nombres.get(k, k): v for k, v in result["ajustes"].items()}
    result["como_aplicar"] = MIRAR_ANTES
    result.update(_reglas(category))
    out: list = [_json(result)]
    if edit:
        img = previews.embedded_jpeg(edit.photo.path)
        if img is not None:
            out.append(Image(data=previews.to_jpeg_bytes(previews.orient(img, edit.photo.orientation), 1200), format="jpeg"))
        else:
            out.append("No puedo ver el original (¿disco desconectado?). No edites esta foto sin mirarla.")
    return out


@mcp.tool()
def compare_to_style(local_id: int, category: str | None = None) -> str:
    """Compara la edición actual de una foto con tu estilo habitual y dice qué deslizadores están fuera de tu rango."""
    prof = _profile()
    edit = make_photo_edit(cat(), local_id)
    category = category or default_category(edit)
    return _json(compare(prof, category, edit))


@mcp.tool()
def review_edit(local_id: int) -> list:
    """Revisa una foto DESPUÉS de que la IA la editó: muestra cómo quedó junto a la original y, si el fotógrafo la
    retocó, qué cambió él. Sirve para ver en qué se pasó la IA, qué le faltó y qué mejorar en la próxima."""
    edit = make_photo_edit(cat(), local_id)
    cambio = corrections(edit, PASO_IA)
    if cambio is None:
        return [_json({"estado": f"Sin edición de la IA: no tiene el paso de historial '{PASO_IA}'."})]
    retocada = not solo_ia(edit.steps)
    data = {
        "estado": "retocada después de la IA" if retocada else "tal como la dejó la IA",
        "que_hacer": (
            "No la toques: compara las dos versiones, di en qué te pasaste o te quedaste corto y anótalo. "
            "'cambios' incluye todo lo hecho después de la IA."
            if retocada else REVISAR + "Corrige solo lo que haga falta."
        ),
        **cambio,
    }
    path = previews.edited_preview_path(cat(), local_id)
    if path:
        data["como_quedo"] = previews.image_stats(previews.load_image(path, edit.photo.orientation))
    return [_json(data), *view_photo(local_id, "ambas")]


@mcp.tool()
def list_categories() -> str:
    """Lista los tipos de sesión que el MCP sabe reconocer y las palabras que usa para cada uno."""
    from .categories import DEFAULT_RULES

    cfg = load_config()
    rules = {k: list(v) for k, v in DEFAULT_RULES.items()}
    for k, v in (cfg.get("categorias") or {}).items():
        rules.setdefault(k, []).extend(v)
    return _json({"categorias": rules, "asignaciones_manuales": cfg.get("colecciones", {}), "sin_categoria": UNCLASSIFIED})


# ---------------------------------------------------------------- prompts
@mcp.prompt()
def editar_como_yo(local_id: str) -> str:
    """Edita una foto con mi estilo."""
    return (
        f"Edita la foto con local_id {local_id} con mi estilo:\n"
        "1. suggest_edit(local_id): mira la foto original y mi referencia de estilo. " + MIRAR_ANTES + "\n"
        "2. Mira con view_photo(version='ambas') alguna foto que yo ya edité de la misma escena.\n"
        "3. Di qué necesita esta foto y elige solo esos ajustes. Si ya está bien, no la toques.\n"
        "4. Crea un snapshot y aplica con apply_develop_settings del MCP lightroom-classic.\n"
        "5. Revisa el resultado con review_edit(local_id). " + REVISAR + "Corrige en qué te pasaste o qué faltó.\n"
        "6. Explícame qué cambiaste y por qué."
    )


def main() -> None:
    import sys

    if len(sys.argv) > 1 and sys.argv[1] == "watch":
        from .watch import main as watch_main

        watch_main(sys.argv[2:])
        return
    if len(sys.argv) > 1 and sys.argv[1] == "publicar":
        from .publicar import main as publicar_main

        publicar_main()
        return
    mcp.run()


if __name__ == "__main__":
    main()
