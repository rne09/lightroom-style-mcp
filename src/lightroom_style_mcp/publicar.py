"""Prepara lo aprendido para el repositorio público.

Uso (dentro del repositorio):  lightroom-style-mcp publicar

1. Escribe aprendizaje/ESTILO.md con números y reglas, sin clientes, fotos ni rutas.
2. Revisa todo lo que git subiría y termina con error si encuentra datos privados.
No hace commit ni push.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from . import config, memory
from .catalog import Catalog
from .categories import Classifier, normalize
from .style import PARAMS, _category_profile

MIN_FOTOS = 3
_CORREO = re.compile(r"\w[\w.+-]*@[\w-]+\.[\w.]+")
_CORREO_PUBLICO = re.compile(r"noreply|example\.|ejemplo\.")
_RUTA = re.compile(r"(?:/Users/|/home/|C:\\Users\\)\w+")
_FOTO = re.compile(r"\b(?:DSC|IMG|HDR|_MG)_?\d{4,}", re.I)
_PROHIBIDOS = {
    ".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff", ".psd", ".xmp", ".arw", ".nef", ".cr2", ".cr3", ".raf", ".dng",
    ".lrcat", ".lrcat-wal", ".db", ".sqlite",
}
# Palabras corrientes en nombres de colecciones que no identifican a nadie
_COMUNES = set("sin coleccion colecciones sesion sesiones foto fotos fotografia primera ano anos con del las los para "
               "the and importacion anterior previo mejores favoritas seleccion editadas entrega final".split())


# ---------------------------------------------------------------- resumen
def _tabla(prof: dict) -> list[str]:
    out = ["| Ajuste | Típico | Rango habitual | Lo usa en |", "|---|---|---|---|"]
    for sdk, _, _ in PARAMS.values():
        final = (prof["ajustes"].get(sdk) or {}).get("final")
        uso = (final or {}).get("uso_pct", 100)
        if final and uso >= 15:
            out.append(f"| {sdk} | {final['mediana']:g} | {final['p25']:g} a {final['p75']:g} | {uso} % |")
    return out


def _seccion(titulo: str, prof: dict) -> list[str]:
    out = [f"### {titulo}", "", *_tabla(prof), ""]
    out.append(f"- Blanco y negro: {prof['blanco_y_negro_pct']} %. Recorte: {prof['recorte_pct']} %.")
    for nombre, m in list((prof.get("mascaras") or {}).items())[:6]:
        locales = ", ".join(f"{k.removeprefix('local_')} {v['mediana']:+g}" for k, v in m["ajustes_locales"].items())
        out.append(f"- Máscara «{nombre}» en el {m['fotos_pct']} %: {locales or 'sin ajustes'} (escala de −1 a 1).")
    pasos = [p["paso"] for p in (prof.get("flujo_de_trabajo") or [])[:8]]
    if pasos:
        out.append(f"- Orden habitual: {' → '.join(pasos)}.")
    reglas = prof.get("cuando") or {}
    for grupo in ("valores", "decisiones"):
        for nombre, r in (reglas.get(grupo) or {}).items():
            out.append(f"- Cuándo usa {nombre}: {r['explicacion']}")
    return [*out, ""]


def resumen(perfil: dict, ediciones: list, reglas: list[dict]) -> str:
    """Texto público: solo estadísticas por tipo de sesión y reglas."""
    out = [
        "# Estilo aprendido", "",
        "Archivo generado con `uv run lightroom-style-mcp publicar`; no lo edites a mano. "
        "Los valores son una referencia: antes de editar hay que mirar la foto.", "",
    ]
    for titulo, grupo in (
        ("## Reglas dichas por el fotógrafo", [r for r in reglas if not r.get("deducida")]),
        ("## Guía deducida de sus ediciones", [r for r in reglas if r.get("deducida")]),
    ):
        if grupo:
            out += [titulo, ""]
            out += [f"- {r['regla']}" + (f" (solo {r['categoria']})" if r.get("categoria") else "") for r in grupo] + [""]
    out += ["## Por tipo de sesión", ""]
    for cat, prof in perfil["categorias"].items():
        previo = prof.get("origen") == "perfil_base"
        nuevas = [e for e in ediciones if cat in e.categories] if previo else []
        if len(nuevas) >= MIN_FOTOS:
            out += _seccion(f"{cat}: sesión reciente ({len(nuevas)} fotos)", _category_profile(nuevas))
        out += _seccion(f"{cat}: {'trabajos anteriores' if previo else 'aprendido'} ({prof['fotos']} fotos)", prof)
    return "\n".join(out).rstrip() + "\n"


# ---------------------------------------------------------------- privacidad
def nombres_privados(perfiles: list[dict], fotos: list, cfg: dict) -> set[str]:
    """Nombres de clientes (y sus partes) que nunca deben aparecer en el repositorio."""
    nombres = set(cfg.get("colecciones") or {})
    for p in perfiles:
        for cols in (p.get("colecciones_por_categoria") or {}).values():
            nombres |= set(cols)
    for f in fotos:
        nombres |= {*f.collections, *f.collection_sets, *f.keywords}
    clasificador = Classifier()
    publicas = _COMUNES | {normalize(w).strip() for w in cfg.get("palabras_publicas") or []}
    out = set()
    for nombre in nombres:
        partes = re.findall(r"[a-z0-9]{3,}", normalize(str(nombre)))
        out |= {w for w in partes if w not in publicas and not w.isdigit() and not clasificador.match_text(w)}
    return out


def revisar_texto(texto: str, privados: set[str]) -> list[tuple[int, str]]:
    patron = re.compile(rf"(?<![a-z0-9])({'|'.join(map(re.escape, sorted(privados)))})(?![a-z0-9])") if privados else None
    out = []
    for n, linea in enumerate(texto.splitlines(), 1):
        if patron and (m := patron.search(normalize(linea))):
            out.append((n, f"nombre privado «{m[1]}»"))
        if any(not _CORREO_PUBLICO.search(c) for c in _CORREO.findall(linea)):
            out.append((n, "correo electrónico"))
        if _RUTA.search(linea):
            out.append((n, "ruta de tu equipo"))
        if _FOTO.search(linea):
            out.append((n, "nombre de una foto"))
    return out


def _git(raiz: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=raiz, capture_output=True, text=True, errors="replace")
    return r.stdout if r.returncode == 0 else ""


def revisar_repo(raiz: Path, privados: set[str]) -> list[str]:
    """Revisa los archivos que git subiría y los commits que aún no están en GitHub."""
    out = []
    for nombre in _git(raiz, "ls-files", "-co", "--exclude-standard").splitlines():
        archivo = raiz / nombre
        if archivo.name == "uv.lock" or not archivo.is_file():
            continue
        out += [f"{nombre}: {que} en el nombre del archivo" for _, que in revisar_texto(nombre, privados)]
        if archivo.suffix.lower() in _PROHIBIDOS:
            out.append(f"{nombre}: no se suben fotos, catálogos ni bases de datos")
            continue
        texto = archivo.read_text(encoding="utf-8", errors="replace")
        out += [f"{nombre}:{n}: {que}" for n, que in revisar_texto(texto, privados)]
    # lo añadido en commits sin subir también se publica, aunque después se haya borrado
    pendientes = _git(raiz, "log", "-p", "--format=%B", "@{u}..HEAD", "--", ".", ":!uv.lock")
    agregado = "\n".join(x for x in pendientes.splitlines() if not x.startswith("-"))
    out += [f"commits sin subir: {que}" for _, que in revisar_texto(agregado, privados)]
    return list(dict.fromkeys(out))


def main() -> None:
    raiz = Path.cwd()
    proyecto = raiz / "pyproject.toml"
    if not proyecto.exists() or 'name = "lightroom-style-mcp"' not in proyecto.read_text(encoding="utf-8"):
        sys.exit("Ejecuta esto dentro de la carpeta del proyecto lightroom-style-mcp.")
    perfil, cfg = config.load_profile(), config.load_config()
    ediciones = memory.recall() if (config.HOME / "memoria.db").exists() else []
    if perfil:
        destino = raiz / "aprendizaje" / "ESTILO.md"
        destino.parent.mkdir(exist_ok=True)
        destino.write_text(resumen(perfil, ediciones, cfg.get("reglas") or []), encoding="utf-8")
        print(f"Actualizado: {destino.relative_to(raiz)}")
    else:
        print("En este equipo no hay estilo aprendido: dejo ESTILO.md como está.")

    fotos = [e.photo for e in ediciones]
    try:
        fotos += Catalog().photos()
    except Exception as exc:
        print(f"Aviso: no pude leer el catálogo para saber los nombres de clientes ({exc}).")
    privados = nombres_privados([config._read(f) for f in config.HOME.glob("*.json")], fotos, cfg)
    if not privados:
        print("Aviso: no conozco nombres de clientes en este equipo; revisa los cambios a mano.")
    problemas = revisar_repo(raiz, privados)
    if problemas:
        print("NO SUBIR. Datos privados encontrados:")
        print("\n".join(f"  {p}" for p in problemas))
        print('Si es una palabra corriente, añádela a "palabras_publicas" en ~/.lightroom-style-mcp/config.json.')
        sys.exit(1)
    print(f"Revisión de privacidad correcta ({len(privados)} palabras privadas buscadas).")
