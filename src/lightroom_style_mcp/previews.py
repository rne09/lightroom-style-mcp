"""Ver las fotos sin capturas de pantalla.

* Vista previa EDITADA: Lightroom guarda JPEG ya renderizados en "<catálogo> Previews.lrdata".
  Se localizan con previews.db (imageId -> uuid + digest).
* ORIGINAL: casi todos los RAW (CR2, CR3, NEF, ARW, RAF, DNG...) llevan un JPEG incrustado
  de la cámara. Lo extraemos sin tocar el archivo.
"""

from __future__ import annotations

import glob
import io
import os
import re

from PIL import Image, ImageOps, ImageStat

from .catalog import Catalog

_SIZE = re.compile(r"_(\d+)$")


def edited_preview_path(catalog: Catalog, local_id: int) -> str | None:
    entry = catalog.preview_cache_entry(local_id)
    if not entry:
        return None
    uuid, digest = entry
    folder = os.path.join(catalog.previews_dir, uuid[0], uuid[:4])
    candidates = glob.glob(os.path.join(folder, f"{uuid}-{digest}_*")) or glob.glob(os.path.join(folder, f"{uuid}-*"))
    if not candidates:
        return None

    def size(p: str) -> int:
        m = _SIZE.search(p)
        return int(m.group(1)) if m else 0

    return max(candidates, key=size)


def embedded_jpeg(raw_path: str, max_bytes: int = 120 * 1024 * 1024) -> Image.Image | None:
    """Busca el JPEG incrustado más grande dentro de un RAW."""
    if not os.path.exists(raw_path):
        return None
    if raw_path.lower().endswith((".jpg", ".jpeg", ".png", ".tif", ".tiff", ".heic")):
        try:
            return Image.open(raw_path)
        except Exception:
            return None
    with open(raw_path, "rb") as fh:
        data = fh.read(max_bytes)
    best, best_px = None, 0
    start = 0
    tried = 0
    while tried < 40:
        i = data.find(b"\xff\xd8\xff", start)
        if i < 0:
            break
        start = i + 3
        tried += 1
        try:
            img = Image.open(io.BytesIO(data[i:]))
            px = img.size[0] * img.size[1]
            if px > best_px:
                img.load()
                best, best_px = img, px
        except Exception:
            continue
    return best


# Códigos de orientación de Lightroom: AB = normal, BC = 90° horario, CD = 180°, DA = 90° antihorario.
_ROTATE = {"BC": -90, "CD": 180, "DA": 90}


def orient(img: Image.Image, code: str | None) -> Image.Image:
    angle = _ROTATE.get((code or "AB").upper())
    return img.rotate(angle, expand=True) if angle else img


def load_image(path: str, orientation: str | None = None) -> Image.Image:
    img = Image.open(path)
    if orientation:
        return orient(img, orientation)
    return ImageOps.exif_transpose(img)


def image_stats(img: Image.Image) -> dict:
    """Lectura objetiva de la imagen: brillo, contraste, recortes y dominante de color."""
    rgb = img.convert("RGB")
    rgb.thumbnail((800, 800))
    lum = rgb.convert("L")
    hist = lum.histogram()
    total = sum(hist)

    def pct(lo: int, hi: int) -> float:
        return round(100 * sum(hist[lo : hi + 1]) / total, 2)

    cum, p = 0, {}
    for q in (1, 5, 50, 95, 99):
        target = total * q / 100
        cum = 0
        for v, c in enumerate(hist):
            cum += c
            if cum >= target:
                p[q] = v
                break
    st = ImageStat.Stat(rgb)
    r, g, b = st.mean
    mean_l = ImageStat.Stat(lum).mean[0]
    std_l = ImageStat.Stat(lum).stddev[0]
    zones = [pct(0, 50), pct(51, 101), pct(102, 152), pct(153, 203), pct(204, 255)]
    return {
        "brillo_medio_0_255": round(mean_l, 1),
        "contraste_desviacion": round(std_l, 1),
        "percentiles_luminancia": {f"p{k}": v for k, v in p.items()},
        "negros_recortados_pct": pct(0, 2),
        "blancos_recortados_pct": pct(253, 255),
        "histograma_5_zonas_pct": dict(zip(["negros", "sombras", "medios", "luces", "blancos"], zones)),
        "rgb_medio": [round(r, 1), round(g, 1), round(b, 1)],
        "dominante": {
            "calido_frio": round(r - b, 1),  # >0 cálida, <0 fría
            "verde_magenta": round(g - (r + b) / 2, 1),  # >0 verdosa, <0 magenta
        },
        "lectura": _read_stats(mean_l, std_l, pct(0, 2), pct(253, 255), r - b, g - (r + b) / 2),
    }


def _read_stats(mean_l, std_l, black_clip, white_clip, warm, green) -> list[str]:
    notes = []
    if mean_l < 85:
        notes.append("se ve oscura / subexpuesta")
    elif mean_l > 170:
        notes.append("se ve muy clara / sobreexpuesta o high-key")
    if std_l > 70:
        notes.append("contraste alto")
    elif std_l < 40:
        notes.append("contraste bajo / plana")
    if black_clip > 2:
        notes.append(f"{black_clip}% de negros recortados")
    if white_clip > 1:
        notes.append(f"{white_clip}% de blancos recortados (altas luces quemadas)")
    if warm > 25:
        notes.append("dominante cálida/naranja")
    elif warm < -15:
        notes.append("dominante fría/azul")
    if green > 8:
        notes.append("dominante verde")
    elif green < -8:
        notes.append("dominante magenta")
    return notes or ["exposición y color equilibrados"]


def to_jpeg_bytes(img: Image.Image, max_side: int = 1600, quality: int = 85) -> bytes:
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()
