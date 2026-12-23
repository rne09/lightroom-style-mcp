import random

from lightroom_style_mcp import cuando
from lightroom_style_mcp.catalog import Photo
from lightroom_style_mcp.style import PhotoEdit


def make(n, fn):
    """Fotos inventadas: fn(luz) devuelve los ajustes."""
    rnd = random.Random(1)
    edits, luces = [], {}
    for i in range(n):
        luz = {"luz_centro": rnd.uniform(-5, -1), "calido_frio": rnd.uniform(-20, 20)}
        settings = ", ".join(f"{k} = {v}" for k, v in fn(luz, rnd).items())
        p = Photo(i, f"g{i}", f"{i}.ARW", "", "RAW", f"2026-01-01T10:{i:02d}:00", None, None, None,
                  has_edits=True, settings_raw=f"s = {{ {settings} }}")
        edits.append(PhotoEdit(p, [], ["navidad"], "conjunto"))
        luces[f"g{i}"] = luz
    return edits, luces


def test_learns_when_and_how_much():
    edits, luces = make(50, lambda luz, r: {
        "Exposure2012": round(-0.4 * luz["luz_centro"], 2),
        "GrainAmount": 30 if luz["calido_frio"] > 0 else 0,
    })
    reglas = cuando.aprender(edits, luces)
    assert reglas["valores"]["Exposure"]["segun"] == "luz_centro"
    assert reglas["decisiones"]["GrainAmount"]["segun"] == "calido_frio"
    valores, usos = cuando.aplicar(reglas, {"luz_centro": -4, "calido_frio": -10})
    assert abs(valores["Exposure"] - 1.6) < 0.05
    assert usos["GrainAmount"] is False


def test_does_not_invent_rules_from_noise():
    edits, luces = make(50, lambda luz, r: {"Exposure2012": round(r.uniform(0, 2), 2)})
    assert "Exposure" not in cuando.aprender(edits, luces)["valores"]


def test_needs_enough_photos():
    edits, luces = make(6, lambda luz, r: {"Exposure2012": 1})
    assert "nota" in cuando.aprender(edits, luces)
