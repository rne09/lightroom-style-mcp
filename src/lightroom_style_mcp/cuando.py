"""Aprende CUÁNDO usas cada ajuste, no solo cuánto.

Mide cómo venía la foto original (luz, sombras, contraste, color) y busca qué relación tiene con lo
que hiciste. Una regla solo se guarda si acierta en fotos que no se usaron para aprenderla; si no,
se sigue usando tu valor típico.
"""

from __future__ import annotations

import math
import os
import statistics
from typing import Callable

from PIL import ImageStat

from .previews import embedded_jpeg
from .style import PARAMS, PhotoEdit, mask_summary

MIN_FOTOS = 15
BLOQUES = 5

RASGOS = {
    "luz_centro": "luz en el centro",
    "luz_bordes": "luz en los bordes",
    "sombras_pct": "% de zonas oscuras",
    "luces_pct": "% de zonas muy claras",
    "contraste": "contraste original",
    "calido_frio": "calidez del color",
    "verde_magenta": "tono verde",
    "iso": "ISO",
    "focal": "distancia focal",
}


def _luz(im) -> float:
    """Brillo medio en pasos de exposición (0 = blanco, -1 = la mitad de luz)."""
    hist = im.histogram()
    return math.log2(max(sum(((v / 255) ** 2.2) * n for v, n in enumerate(hist)) / sum(hist), 1e-3))


def medir(photo) -> dict | None:
    """Mide el original. None si el archivo no está disponible (p. ej. disco desconectado)."""
    if not photo.path or not os.path.exists(photo.path):
        return None
    im = embedded_jpeg(photo.path)
    if im is None:
        return None
    im = im.convert("RGB")
    im.thumbnail((600, 600))
    lum = im.convert("L")
    w, h = lum.size
    hist, total = lum.histogram(), w * h
    r, g, b = ImageStat.Stat(im).mean
    marco = lum.copy()
    bordes = [marco.crop(c) for c in ((0, 0, w, h // 5), (0, 4 * h // 5, w, h), (0, 0, w // 5, h), (4 * w // 5, 0, w, h))]
    out = {
        "luz_centro": _luz(lum.crop((w // 4, h // 5, 3 * w // 4, 4 * h // 5))),
        "luz_bordes": statistics.mean(_luz(x) for x in bordes),
        "sombras_pct": 100 * sum(hist[:40]) / total,
        "luces_pct": 100 * sum(hist[235:]) / total,
        "contraste": ImageStat.Stat(lum).stddev[0],
        "calido_frio": r - b,
        "verde_magenta": g - (r + b) / 2,
    }
    if photo.iso:
        out["iso"] = float(photo.iso)
    if photo.focal_length:
        out["focal"] = float(photo.focal_length)
    return {k: round(v, 3) for k, v in out.items()}


# ------------------------------------------------------------------ modelos simples
def _recta(xs, ys):
    mx, my = statistics.fmean(xs), statistics.fmean(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx < 1e-9:
        return None
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
    return my - b * mx, b


def _mejor_recta(datos, rasgos):
    """(rasgo, a, b, ymin, ymax) con menor error en los datos dados."""
    ys = [y for _, y in datos]
    best = None
    for f in rasgos:
        xs = [d[f] for d, _ in datos]
        ab = _recta(xs, ys)
        if ab:
            err = statistics.fmean(abs(ab[0] + ab[1] * x - y) for x, y in zip(xs, ys))
            if best is None or err < best[0]:
                best = (err, (f, *ab, min(ys), max(ys)))
    return best and best[1]


def _pred(regla, d) -> float:
    f, a, b, lo, hi = regla
    return min(hi, max(lo, a + b * d[f]))


def _acierto(pares) -> float:
    """Acierto equilibrado: pesa igual los 'sí' que los 'no'."""
    si = [p for p, y in pares if y]
    no = [not p for p, y in pares if not y]
    return (sum(si) / len(si) + sum(no) / len(no)) / 2 if si and no else 0.5


def _mejor_corte(datos, rasgos):
    """(rasgo, corte, si_mayor) que mejor separa cuándo sí y cuándo no."""
    best = None
    for f in rasgos:
        vals = sorted({d[f] for d, _ in datos})
        cortes = [(p + q) / 2 for p, q in zip(vals, vals[1:])]
        for c in cortes[:: max(1, len(cortes) // 25)]:
            for mayor in (True, False):
                a = _acierto([((d[f] > c) == mayor, y) for d, y in datos])
                if best is None or a > best[0]:
                    best = (a, (f, c, mayor))
    return best and best[1]


def _bloques(n: int):
    """Tramos seguidos de la sesión: evita comprobar una foto con su gemela de ráfaga."""
    for k in range(BLOQUES):
        lo, hi = n * k // BLOQUES, n * (k + 1) // BLOQUES
        yield set(range(lo, hi))


def _regla_valor(datos, rasgos):
    base, conregla, gana = [], [], 0
    for test in _bloques(len(datos)):
        tr = [x for i, x in enumerate(datos) if i not in test]
        te = [datos[i] for i in test]
        m = statistics.median(y for _, y in tr)
        r = _mejor_recta(tr, rasgos)
        if not r:
            return None
        e0, e1 = [abs(m - y) for _, y in te], [abs(_pred(r, d) - y) for d, y in te]
        gana += statistics.fmean(e1) < statistics.fmean(e0)
        base += e0
        conregla += e1
    e0, e1 = statistics.fmean(base), statistics.fmean(conregla)
    if e1 > 0.9 * e0 or gana < 3:
        return None
    return _mejor_recta(datos, rasgos), e0, e1


def _regla_uso(datos, rasgos):
    pares = []
    for test in _bloques(len(datos)):
        tr = [x for i, x in enumerate(datos) if i not in test]
        if len({y for _, y in tr}) < 2:
            return None
        c = _mejor_corte(tr, rasgos)
        if not c:
            return None
        pares += [((datos[i][0][c[0]] > c[1]) == c[2], datos[i][1]) for i in test]
    a = _acierto(pares)
    return (_mejor_corte(datos, rasgos), a) if a >= 0.65 else None


# ------------------------------------------------------------------ aprender y aplicar
DECISIONES: dict[str, Callable[[PhotoEdit], bool]] = {
    "blanco_y_negro": lambda e: bool(e.final.get("ConvertToGrayscale")),
    "mascara": lambda e: bool(mask_summary(e.final)),
}


def aprender(edits: list[PhotoEdit], luces: dict[str, dict]) -> dict:
    filas = sorted((e for e in edits if luces.get(e.photo.global_id)), key=lambda e: str(e.photo.capture_time))
    out: dict = {"fotos_medidas": len(filas), "valores": {}, "decisiones": {}}
    if len(filas) < MIN_FOTOS:
        out["nota"] = f"Hacen falta al menos {MIN_FOTOS} fotos editadas para saber cuándo usas cada ajuste."
        return out
    X = [luces[e.photo.global_id] for e in filas]
    rasgos = [f for f in RASGOS if all(f in d for d in X)]
    decisiones = dict(DECISIONES)
    for key, (sdk, default, _) in PARAMS.items():
        datos = [(d, y) for d, e in zip(X, filas) if (y := e.value(key)) is not None]
        if len(datos) >= MIN_FOTOS and len({y for _, y in datos}) >= 6:
            r = _regla_valor(datos, rasgos)
            if r:
                (f, a, b, lo, hi), e0, e1 = r
                out["valores"][sdk] = {
                    "segun": f, "a": round(a, 4), "b": round(b, 5), "min": lo, "max": hi,
                    "error_valor_tipico": round(e0, 2), "error_con_regla": round(e1, 2),
                    "explicacion": f"a más {RASGOS[f]}, {'más' if b > 0 else 'menos'} {sdk}",
                }
        if default is not None:
            decisiones[sdk] = lambda e, k=key, z=default: abs((e.value(k) or 0) - z) > 1e-6
    for nombre, fn in decisiones.items():
        datos = [(d, fn(e)) for d, e in zip(X, filas)]
        si = sum(y for _, y in datos)
        if min(si, len(datos) - si) < max(5, 0.1 * len(datos)):
            continue  # casi siempre o casi nunca: no hay decisión que aprender
        r = _regla_uso(datos, rasgos)
        if r:
            (f, c, mayor), a = r
            out["decisiones"][nombre] = {
                "segun": f, "corte": round(c, 3), "si_mayor": mayor, "acierto_pct": round(100 * a),
                "explicacion": f"lo usas cuando {RASGOS[f]} es {'mayor' if mayor else 'menor'} que {c:.1f}",
            }
    return out


def aplicar(reglas: dict, luz: dict) -> tuple[dict[str, float], dict[str, bool]]:
    """Valores y decisiones que las reglas proponen para una foto concreta."""
    valores = {
        sdk: _pred((r["segun"], r["a"], r["b"], r["min"], r["max"]), luz)
        for sdk, r in reglas.get("valores", {}).items() if r["segun"] in luz
    }
    usos = {
        n: (luz[r["segun"]] > r["corte"]) == r["si_mayor"]
        for n, r in reglas.get("decisiones", {}).items() if r["segun"] in luz
    }
    return valores, usos
