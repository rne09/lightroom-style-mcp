"""Aprende el estilo de edición a partir del catálogo y genera sugerencias.

Para cada foto editada se miran tres cosas:
  * los ajustes finales (dónde terminaste cada deslizador),
  * el cambio desde la importación (qué moviste y cuánto),
  * el historial (en qué orden trabajas, qué herramientas usas, qué máscaras haces).

Todo se agrupa por tipo de sesión (XV años, boda, estudio...) y se guarda en
~/.lightroom-style-mcp/perfil_estilo.json.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Iterable

from .catalog import Catalog, Photo
from .categories import UNCLASSIFIED, Classifier
from .lua import parse_settings

# nombre en el catálogo -> (nombre en el SDK de Lightroom / apply_develop_settings, valor por defecto, grupo)
PARAMS: dict[str, tuple[str, float | None, str]] = {
    "Temperature": ("Temperature", None, "balance_de_blancos"),
    "Tint": ("Tint", None, "balance_de_blancos"),
    "Exposure2012": ("Exposure", 0, "tono"),
    "Contrast2012": ("Contrast", 0, "tono"),
    "Highlights2012": ("Highlights", 0, "tono"),
    "Shadows2012": ("Shadows", 0, "tono"),
    "Whites2012": ("Whites", 0, "tono"),
    "Blacks2012": ("Blacks", 0, "tono"),
    "Texture": ("Texture", 0, "presencia"),
    "Clarity2012": ("Clarity", 0, "presencia"),
    "Dehaze": ("Dehaze", 0, "presencia"),
    "Vibrance": ("Vibrance", 0, "presencia"),
    "Saturation": ("Saturation", 0, "presencia"),
    "ParametricShadows": ("ParametricShadows", 0, "curva"),
    "ParametricDarks": ("ParametricDarks", 0, "curva"),
    "ParametricLights": ("ParametricLights", 0, "curva"),
    "ParametricHighlights": ("ParametricHighlights", 0, "curva"),
    "SplitToningShadowHue": ("SplitToningShadowHue", 0, "gradacion_color"),
    "SplitToningShadowSaturation": ("SplitToningShadowSaturation", 0, "gradacion_color"),
    "SplitToningHighlightHue": ("SplitToningHighlightHue", 0, "gradacion_color"),
    "SplitToningHighlightSaturation": ("SplitToningHighlightSaturation", 0, "gradacion_color"),
    "SplitToningBalance": ("SplitToningBalance", 0, "gradacion_color"),
    "ColorGradeMidtoneHue": ("ColorGradeMidtoneHue", 0, "gradacion_color"),
    "ColorGradeMidtoneSat": ("ColorGradeMidtoneSat", 0, "gradacion_color"),
    "ColorGradeGlobalHue": ("ColorGradeGlobalHue", 0, "gradacion_color"),
    "ColorGradeGlobalSat": ("ColorGradeGlobalSat", 0, "gradacion_color"),
    "ColorGradeShadowLum": ("ColorGradeShadowLum", 0, "gradacion_color"),
    "ColorGradeMidtoneLum": ("ColorGradeMidtoneLum", 0, "gradacion_color"),
    "ColorGradeHighlightLum": ("ColorGradeHighlightLum", 0, "gradacion_color"),
    "ColorGradeBlending": ("ColorGradeBlending", 50, "gradacion_color"),
    "PostCropVignetteAmount": ("PostCropVignetteAmount", 0, "efectos"),
    "GrainAmount": ("GrainAmount", 0, "efectos"),
    "Sharpness": ("Sharpness", 40, "detalle"),
    "LuminanceSmoothing": ("LuminanceSmoothing", 0, "detalle"),
    "ColorNoiseReduction": ("ColorNoiseReduction", 25, "detalle"),
}
for _color in ("Red", "Orange", "Yellow", "Green", "Aqua", "Blue", "Purple", "Magenta"):
    for _kind in ("Hue", "Saturation", "Luminance"):
        _k = f"{_kind}Adjustment{_color}"
        PARAMS[_k] = (_k, 0, "hsl")

# Los tonos (hue) solo importan si su saturación correspondiente está activa.
HUE_DEPENDS = {
    "SplitToningShadowHue": "SplitToningShadowSaturation",
    "SplitToningHighlightHue": "SplitToningHighlightSaturation",
    "ColorGradeMidtoneHue": "ColorGradeMidtoneSat",
    "ColorGradeGlobalHue": "ColorGradeGlobalSat",
}

# Deslizadores que toca "Ajustes automáticos" y nombre del paso de historial que edita cada uno.
AUTO_PARAMS = ["Exposure2012", "Contrast2012", "Highlights2012", "Shadows2012", "Whites2012", "Blacks2012",
               "Vibrance", "Saturation", "Texture", "Clarity2012", "Dehaze"]
_STEP_PARAM = {
    "Exposición": "Exposure2012", "Exposure": "Exposure2012",
    "Contraste": "Contrast2012", "Contrast": "Contrast2012",
    "Iluminaciones": "Highlights2012", "Highlights": "Highlights2012",
    "Sombras": "Shadows2012", "Shadows": "Shadows2012",
    "Blancos": "Whites2012", "Whites": "Whites2012",
    "Negros": "Blacks2012", "Blacks": "Blacks2012",
    "Intensidad": "Vibrance", "Vibrance": "Vibrance",
    "Saturación": "Saturation", "Saturation": "Saturation",
    "Textura": "Texture", "Texture": "Texture",
    "Claridad": "Clarity2012", "Clarity": "Clarity2012",
    "Neblina": "Dehaze", "Dehaze": "Dehaze",
}
_AUTO_STEP = re.compile(r"ajustes autom|auto ?tone|auto settings|automático", re.I)

# Parámetros que dependen de cada foto: se aprenden como "cambio desde la importación".
RELATIVE = {"Exposure2012"}

TEMP_BINS = [(0, 3500, "muy_calida(<3500K)"), (3500, 4500, "calida(3500-4500K)"),
             (4500, 5500, "neutra(4500-5500K)"), (5500, 6500, "fria(5500-6500K)"), (6500, 99999, "muy_fria(>6500K)")]
ISO_BINS = [(0, 401, "iso<=400"), (401, 1601, "iso400-1600"), (1601, 10**7, "iso>1600")]

MASK_LISTS = ("MaskGroupBasedCorrections", "PaintBasedCorrections", "GradientBasedCorrections",
              "CircularGradientBasedCorrections")


# --------------------------------------------------------------------- utilidades
def _num(v: Any) -> float | None:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _quantile(sorted_vals: list[float], q: float) -> float:
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q
    lo, hi = int(pos), min(int(pos) + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def _r(x: float, param: str = "") -> float:
    if param.startswith("Exposure") or abs(x) < 3:
        return round(x, 2)
    return round(x, 1) if abs(x) < 100 else round(x)


def stats(values: Iterable[float], default: float | None = None, param: str = "") -> dict | None:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    out = {
        "n": len(vals),
        "mediana": _r(statistics.median(vals), param),
        "p25": _r(_quantile(vals, 0.25), param),
        "p75": _r(_quantile(vals, 0.75), param),
        "min": _r(vals[0], param),
        "max": _r(vals[-1], param),
    }
    if default is not None:
        out["uso_pct"] = round(100 * sum(1 for v in vals if abs(v - default) > 1e-6) / len(vals))
    return out


def _bin(value: float | None, bins) -> str | None:
    if value is None:
        return None
    for lo, hi, name in bins:
        if lo <= value < hi:
            return name
    return None


_STEP_NUM = re.compile(r"\s*\d+\b")
# Pasos que no son edición: importar, publicar, exportar.
_IMPORT = re.compile(r"^(importar|import|importación|publicar|publish|exportar|export)\b", re.I)


def normalize_step(name: str | None) -> str | None:
    if not name or _IMPORT.match(name):
        return None
    name = re.sub(r"\(.*?\)", "", name)
    return _STEP_NUM.sub("", name).strip(" :")


def mask_summary(settings: dict) -> list[dict]:
    """Lista de máscaras/ajustes locales: tipo y ajustes locales distintos de cero."""
    out = []
    for key in MASK_LISTS:
        corrections = settings.get(key)
        if isinstance(corrections, dict):
            corrections = [v for k, v in sorted(corrections.items(), key=lambda kv: str(kv[0]))]
        if not isinstance(corrections, list):
            continue
        for corr in corrections:
            if not isinstance(corr, dict) or corr.get("CorrectionActive") is False:
                continue
            masks = corr.get("CorrectionMasks") or []
            if isinstance(masks, dict):
                masks = list(masks.values())
            kinds = []
            for m in masks if isinstance(masks, list) else []:
                if isinstance(m, dict):
                    label = m.get("MaskName") or m.get("What") or ""
                    label = _STEP_NUM.sub("", str(label)).replace("Mask/", "").strip()
                    if m.get("MaskInverted"):
                        label += " (invertida)"
                    if label:
                        kinds.append(label)
            kind = " + ".join(dict.fromkeys(kinds)) or corr.get("CorrectionName") or key.replace("BasedCorrections", "")
            local = {
                k: _num(v)
                for k, v in corr.items()
                if isinstance(k, str) and k.startswith("Local") and _num(v) not in (None, 0.0)
                and not k.startswith("LocalCurveRefineSaturation")
            }
            out.append({"tipo": kind, "ajustes": local})
    return out


def describe_settings(settings: dict) -> dict:
    """Resumen legible de los ajustes de una foto (solo lo que no está en su valor por defecto)."""
    out: dict[str, Any] = {}
    for key, (sdk, default, group) in PARAMS.items():
        v = _num(settings.get(key))
        if v is None:
            continue
        if default is not None and abs(v - default) < 1e-6:
            continue
        if key in HUE_DEPENDS and not _num(settings.get(HUE_DEPENDS[key])):
            continue
        out.setdefault(group, {})[sdk] = v
    look = settings.get("Look")
    out["perfil"] = look.get("Name") if isinstance(look, dict) else settings.get("CameraProfile")
    out["balance_blancos"] = settings.get("WhiteBalance")
    out["blanco_y_negro"] = bool(settings.get("ConvertToGrayscale"))
    out["correccion_lente"] = bool(settings.get("LensProfileEnable"))
    masks = mask_summary(settings)
    if masks:
        out["mascaras"] = masks
    if settings.get("RetouchInfo"):
        out["retoques_pincel_corrector"] = len(settings["RetouchInfo"]) if isinstance(settings["RetouchInfo"], (list, dict)) else True
    return out


# ------------------------------------------------------------- análisis por foto
class PhotoEdit:
    """Toda la información de edición de una foto lista para estadística."""

    def __init__(self, photo: Photo, steps: list[dict], categories: list[str], source: str):
        self.photo = photo
        self.categories = categories
        self.source = source
        self.final = photo.settings
        self.steps = steps
        self.initial: dict = parse_settings(steps[0]["_raw"]) if steps else {}
        self.as_shot_temp = self._as_shot_temperature()
        self.auto_values = self._auto_values()

    def _auto_values(self) -> dict[str, float] | None:
        """Valores que puso 'Ajustes automáticos' (Lightroom los guarda como -999999 y los
        resuelve en el paso siguiente). Devuelve None si no se usó el automático."""
        idx = next((i for i, st in enumerate(self.steps) if _AUTO_STEP.search(st["nombre"] or "")), None)
        if idx is None:
            return None
        after = self.steps[idx + 1 :]
        if not after:
            src = self.final  # solo automático: lo final ES el automático
            return {k: v for k in AUTO_PARAMS if (v := _num(src.get(k))) is not None}
        nxt = parse_settings(after[0]["_raw"])
        values = {k: v for k in AUTO_PARAMS if (v := _num(nxt.get(k))) is not None and v > -999000}
        # el paso siguiente ya trae TU cambio en un deslizador: lo descontamos
        edited = _STEP_PARAM.get(normalize_step(after[0]["nombre"]) or "")
        rel = _num(str(after[0].get("cambio") or "").replace(",", ".").replace("+", ""))
        if edited in values:
            if rel is not None:
                values[edited] -= rel
            else:
                values.pop(edited)
        return values

    def after_auto(self, key: str) -> float | None:
        """Cuánto moviste un deslizador DESPUÉS del automático."""
        if not self.auto_values or key not in self.auto_values:
            return None
        fin = self.value(key)
        return None if fin is None else fin - self.auto_values[key]

    def _as_shot_temperature(self) -> float | None:
        if self.final.get("WhiteBalance") == "As Shot":
            return _num(self.final.get("Temperature"))
        for step in self.steps[:12]:
            s = parse_settings(step["_raw"])
            if s.get("WhiteBalance") == "As Shot" and _num(s.get("Temperature")):
                return _num(s.get("Temperature"))
        return None

    def value(self, key: str) -> float | None:
        v = _num(self.final.get(key))
        if key in HUE_DEPENDS and not _num(self.final.get(HUE_DEPENDS[key])):
            return None
        if v is None and PARAMS[key][1] is not None:
            v = float(PARAMS[key][1])
        return v

    def delta(self, key: str) -> float | None:
        if key == "Temperature":
            fin = _num(self.final.get("Temperature"))
            return fin - self.as_shot_temp if fin is not None and self.as_shot_temp else None
        fin = self.value(key)
        if fin is None:
            return None
        ini = _num(self.initial.get(key))
        if ini is None:
            ini = PARAMS[key][1]
        return fin - ini if ini is not None else None

    def step_sequence(self) -> list[str]:
        seq = []
        for s in self.steps:
            n = normalize_step(s["nombre"])
            if n:
                seq.append(n)
        return seq


# ------------------------------------------------------------------ perfil
def _category_profile(edits: list[PhotoEdit]) -> dict:
    prof: dict[str, Any] = {"fotos": len(edits)}

    # Ajustes finales y cambios desde la importación
    ajustes: dict[str, dict] = {}
    for key, (sdk, default, group) in PARAMS.items():
        final = stats((e.value(key) for e in edits), default, key)
        if not final:
            continue
        if default is not None and final.get("uso_pct", 0) == 0:
            continue
        entry = {"grupo": group, "final": final}
        d = stats((e.delta(key) for e in edits), None, key)
        if d:
            entry["cambio_desde_importacion"] = d
        ajustes[sdk] = entry
    prof["ajustes"] = ajustes

    # ¿Partes del automático? Entonces lo importante es cuánto lo corriges.
    con_auto = [e for e in edits if e.auto_values]
    prof["usa_ajustes_automaticos_pct"] = round(100 * len(con_auto) / len(edits))
    if con_auto:
        retoques = {}
        for key in AUTO_PARAMS:
            st_ = stats((e.after_auto(key) for e in con_auto), 0, key)
            if st_:
                retoques[PARAMS[key][0]] = st_
        prof["retoques_despues_del_automatico"] = retoques

    # Elecciones categóricas
    def count(fn) -> dict:
        c = Counter(fn(e) for e in edits)
        total = sum(c.values())
        return {str(k): round(100 * v / total) for k, v in c.most_common(6)}

    prof["perfil_de_camara_pct"] = count(
        lambda e: (e.final.get("Look") or {}).get("Name") if isinstance(e.final.get("Look"), dict) else e.final.get("CameraProfile")
    )
    prof["modo_balance_blancos_pct"] = count(lambda e: e.final.get("WhiteBalance"))
    prof["blanco_y_negro_pct"] = round(100 * sum(bool(e.final.get("ConvertToGrayscale")) for e in edits) / len(edits))
    prof["correccion_lente_pct"] = round(100 * sum(bool(e.final.get("LensProfileEnable")) for e in edits) / len(edits))
    prof["recorte_pct"] = round(
        100 * sum(
            1 for e in edits
            if abs(_num(e.final.get("CropAngle")) or 0) > 0.01
            or (_num(e.final.get("CropRight")) or 1) < 0.999 or (_num(e.final.get("CropBottom")) or 1) < 0.999
            or (_num(e.final.get("CropLeft")) or 0) > 0.001 or (_num(e.final.get("CropTop")) or 0) > 0.001
        ) / len(edits)
    )

    # Reglas de balance de blancos según la luz original
    wb: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for e in edits:
        fin = _num(e.final.get("Temperature"))
        b = _bin(e.as_shot_temp, TEMP_BINS)
        if b and fin:
            wb[b].append((e.as_shot_temp, fin))
    prof["balance_blancos_por_luz"] = {
        b: {
            "fotos": len(v),
            "temperatura_original_mediana": round(statistics.median(x for x, _ in v)),
            "temperatura_final_mediana": round(statistics.median(y for _, y in v)),
            "cambio_mediano_K": round(statistics.median(y - x for x, y in v)),
        }
        for b, v in sorted(wb.items())
    }

    # Exposición según ISO (cuanto más ISO, normalmente más oscura venía la escena)
    iso: dict[str, list[float]] = defaultdict(list)
    for e in edits:
        b = _bin(_num(e.photo.iso), ISO_BINS)
        d = e.delta("Exposure2012")
        if b and d is not None:
            iso[b].append(d)
    prof["exposicion_por_iso"] = {b: stats(v, None, "Exposure") for b, v in sorted(iso.items())}

    # Máscaras y ajustes locales
    masks: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    mask_photos: Counter = Counter()
    for e in edits:
        seen = set()
        for m in mask_summary(e.final):
            seen.add(m["tipo"])
            for k, v in m["ajustes"].items():
                masks[m["tipo"]][k].append(v)
        mask_photos.update(seen)
    prof["mascaras"] = {
        kind: {
            "fotos_pct": round(100 * mask_photos[kind] / len(edits)),
            "ajustes_locales": {k.replace("Local", "local_"): stats(v, None, k) for k, v in params.items() if len(v) >= 1},
        }
        for kind, params in sorted(masks.items(), key=lambda kv: -mask_photos[kv[0]])
    }

    # Flujo de trabajo: qué pasos usas y en qué orden
    freq: Counter = Counter()
    pos: dict[str, list[float]] = defaultdict(list)
    pasted = 0
    for e in edits:
        seq = e.step_sequence()
        if not seq:
            continue
        if any(re.search(r"pegar|sincroniz|paste|sync", s, re.I) for s in seq):
            pasted += 1
        firsts: dict[str, int] = {}
        for i, s in enumerate(seq):
            firsts.setdefault(s, i)
        for s, i in firsts.items():
            freq[s] += 1
            pos[s].append(i / max(len(seq) - 1, 1))
    flujo = [
        {"paso": s, "fotos_pct": round(100 * n / len(edits)), "posicion_media": round(statistics.mean(pos[s]), 2)}
        for s, n in freq.items()
        if n / len(edits) >= 0.1
    ]
    prof["flujo_de_trabajo"] = sorted(flujo, key=lambda x: x["posicion_media"])
    prof["fotos_con_ajustes_pegados_o_sincronizados_pct"] = round(100 * pasted / len(edits))
    prof["camaras"] = dict(Counter(e.photo.camera for e in edits if e.photo.camera).most_common(3))
    return prof


def build_profile_from_edits(edits: list[PhotoEdit], catalog_path: str, min_photos: int = 3) -> dict:
    by_cat: dict[str, list[PhotoEdit]] = defaultdict(list)
    for e in edits:
        for c in e.categories:
            by_cat[c].append(e)

    profile = {
        "version": 1,
        "creado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "catalogo": catalog_path,
        "fotos_analizadas": len(edits),
        "general": _category_profile(edits) if edits else {},
        "categorias": {},
        "categorias_con_pocas_fotos": {},
        "colecciones_por_categoria": {},
    }
    for cat, items in sorted(by_cat.items()):
        if len(items) >= min_photos:
            profile["categorias"][cat] = _category_profile(items)
        else:
            profile["categorias_con_pocas_fotos"][cat] = len(items)
        cols = Counter(c for e in items for c in (e.photo.collections or ["(sin colección)"]))
        profile["colecciones_por_categoria"][cat] = dict(cols.most_common())
    return profile


# ------------------------------------------------------------------ sugerencias
MIN_USE_PCT = 30


def _pick_category(profile: dict, category: str | None) -> tuple[dict, str]:
    cats = profile.get("categorias", {})
    if category and category in cats:
        return cats[category], category
    if category:
        return profile.get("general", {}), f"general (no hay suficientes fotos de '{category}')"
    return profile.get("general", {}), "general"


def suggest(profile: dict, category: str | None, photo_edit: PhotoEdit | None = None) -> dict:
    """Ajustes sugeridos listos para apply_develop_settings del MCP lightroom-classic."""
    prof, used = _pick_category(profile, category)
    if not prof:
        raise ValueError("Todavía no hay perfil. Ejecuta learn_style primero.")
    settings: dict[str, float] = {}
    razones: dict[str, str] = {}
    for sdk, entry in prof.get("ajustes", {}).items():
        final = entry["final"]
        uso = final.get("uso_pct", 100)
        if uso < MIN_USE_PCT:
            continue
        if sdk == "Temperature":
            continue  # se trata aparte
        if sdk == "Exposure":
            d = entry.get("cambio_desde_importacion", {}).get("mediana", 0)
            current = (_num(photo_edit.initial.get("Exposure2012")) or 0) if photo_edit else 0
            iso_rule = None
            if photo_edit:
                b = _bin(_num(photo_edit.photo.iso), ISO_BINS)
                iso_rule = (prof.get("exposicion_por_iso") or {}).get(b) if b else None
            if iso_rule and iso_rule.get("n", 0) >= 3:
                d = iso_rule["mediana"]
                razones[sdk] = f"cambio típico de exposición con {b}: {d:+}"
            else:
                razones[sdk] = f"cambio típico de exposición: {d:+}"
            settings[sdk] = round((current or 0) + d, 2)
            continue
        settings[sdk] = final["mediana"]
        razones[sdk] = f"valor típico {final['mediana']} (rango habitual {final['p25']} a {final['p75']}, usado en {uso}% de fotos)"

    # Balance de blancos
    temp = prof.get("ajustes", {}).get("Temperature")
    if temp:
        as_shot = photo_edit.as_shot_temp if photo_edit else None
        rule = (prof.get("balance_blancos_por_luz") or {}).get(_bin(as_shot, TEMP_BINS) or "")
        if as_shot and rule:
            settings["Temperature"] = round(as_shot + rule["cambio_mediano_K"])
            razones["Temperature"] = (
                f"la foto vino a {round(as_shot)}K; con esta luz sueles mover {rule['cambio_mediano_K']:+}K"
            )
        elif as_shot and temp.get("cambio_desde_importacion"):
            dk = temp["cambio_desde_importacion"]["mediana"]
            settings["Temperature"] = round(as_shot + dk)
            razones["Temperature"] = f"la foto vino a {round(as_shot)}K; sueles mover {dk:+}K"
        else:
            settings["Temperature"] = temp["final"]["mediana"]
            razones["Temperature"] = f"temperatura final típica {temp['final']['mediana']}K"

    modo_auto = (prof.get("usa_ajustes_automaticos_pct") or 0) >= 50
    retoques_auto = {}
    if modo_auto:
        for sdk, st_ in (prof.get("retoques_despues_del_automatico") or {}).items():
            retoques_auto[sdk] = st_["mediana"]
        # lo que decide el automático no se fija; lo demás (balance, HSL, color...) sí
        auto_sdk = {PARAMS[k][0] for k in AUTO_PARAMS}
        settings = {k: v for k, v in settings.items() if k not in auto_sdk}
        razones = {k: v for k, v in razones.items() if k not in auto_sdk}
        if photo_edit and photo_edit.auto_values:
            settings.update({
                PARAMS[k][0]: _r(photo_edit.auto_values[k] + retoques_auto.get(PARAMS[k][0], 0), k)
                for k in photo_edit.auto_values
            })
            razones["automatico"] = "valores del automático de esta foto + tu retoque típico"
    return {
        "categoria_usada": used,
        "fotos_de_referencia": prof.get("fotos"),
        "modo": "automatico_mas_retoques" if modo_auto else "ajustes_fijos",
        "pasos": (
            ["1. auto_tone (Ajustes automáticos) en la foto",
             "2. get_develop_settings para leer lo que puso el automático",
             "3. sumar 'retoques_despues_del_automatico' a esos valores",
             "4. apply_develop_settings con 'ajustes' + el resultado del paso 3"]
            if modo_auto else ["apply_develop_settings con 'ajustes'"]
        ),
        "retoques_despues_del_automatico": retoques_auto,
        "ajustes": settings,
        "por_que": razones,
        "mascaras_habituales": {k: v for k, v in list((prof.get("mascaras") or {}).items())[:4] if v["fotos_pct"] >= 20},
        "blanco_y_negro_pct": prof.get("blanco_y_negro_pct"),
        "como_aplicar": "Pasa 'ajustes' a apply_develop_settings del MCP lightroom-classic (con local_ids de la foto).",
    }


def compare(profile: dict, category: str | None, photo_edit: PhotoEdit) -> dict:
    prof, used = _pick_category(profile, category)
    fuera, dentro = {}, []
    for key, (sdk, default, _g) in PARAMS.items():
        entry = (prof.get("ajustes") or {}).get(sdk)
        if not entry:
            continue
        v = photo_edit.value(key)
        if v is None:
            continue
        f = entry["final"]
        if v < f["p25"] or v > f["p75"]:
            fuera[sdk] = {"foto": _r(v, key), "tu_rango_habitual": [f["p25"], f["p75"]], "mediana": f["mediana"]}
        else:
            dentro.append(sdk)
    return {"categoria_usada": used, "fuera_de_tu_rango": fuera, "dentro_de_tu_rango": dentro}


def corrections(edit: PhotoEdit, ai_step: str) -> dict | None:
    """Qué cambió en la foto después de la última edición de la IA. None si la IA no la editó."""
    idx = max((i for i, s in enumerate(edit.steps) if (s["nombre"] or "").startswith(ai_step)), default=None)
    if idx is None:
        return None
    ia = parse_settings(edit.steps[idx]["_raw"])
    cambios = {}
    for key, (sdk, default, _) in PARAMS.items():
        fin, antes = edit.value(key), _num(ia.get(key))
        if antes is None:  # la IA no lo tocó: vale lo que traía la foto
            de_camara = edit.as_shot_temp if key == "Temperature" else _num(edit.initial.get(key))
            antes = default if de_camara is None else de_camara
        if fin is not None and antes is not None and abs(fin - antes) > 1e-6:
            cambios[sdk] = {"ia": antes, "final": fin, "cambio": round(fin - antes, 2)}
        elif fin is not None and antes is None and edit.final.get("WhiteBalance") == "Custom":
            cambios[sdk] = {"ia": "como vino de la cámara", "final": fin}
    antes_masc = [m["tipo"] for m in mask_summary(ia)]
    nuevas = []
    for m in mask_summary(edit.final):
        if m["tipo"] in antes_masc:
            antes_masc.remove(m["tipo"])
        else:
            nuevas.append(m)
    return {
        "cambios": cambios,
        "mascaras_nuevas": nuevas,
        "pasos_despues": [s["nombre"] for s in edit.steps[idx + 1 :] if s["nombre"]],
    }


def make_photo_edit(catalog: Catalog, local_id: int) -> PhotoEdit:
    photos = catalog.photos(local_ids=[local_id])
    if not photos:
        raise ValueError(f"No encontré la foto con local_id {local_id}")
    p = photos[0]
    cats, src = Classifier().classify_photo(p)
    return PhotoEdit(p, catalog.history(local_id), cats, src)


def default_category(edit: PhotoEdit) -> str | None:
    cats = [c for c in edit.categories if c != UNCLASSIFIED]
    return cats[0] if cats else None
