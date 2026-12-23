import zlib

from lightroom_style_mcp.categories import Classifier
from lightroom_style_mcp.lua import parse_lua_table, parse_settings
from lightroom_style_mcp.style import normalize_step


SAMPLE = '''s = { Exposure2012 = -0.49, Highlights2012 = -87, ConvertToGrayscale = false,
Look = { Name = "Adobe Color", Group = { ["x-default"] = "Profiles" } },
ToneCurvePV2012 = { 0, 0, 255, 255 }, Note = "dice \\"hola\\"" }'''


def test_parse_lua_table():
    s = parse_lua_table(SAMPLE)
    assert s["Exposure2012"] == -0.49
    assert s["Highlights2012"] == -87
    assert s["ConvertToGrayscale"] is False
    assert s["Look"]["Name"] == "Adobe Color"
    assert s["Look"]["Group"]["x-default"] == "Profiles"
    assert s["ToneCurvePV2012"] == [0, 0, 255, 255]
    assert s["Note"] == 'dice "hola"'


def test_parse_compressed_settings():
    raw = len(SAMPLE).to_bytes(4, "big") + zlib.compress(SAMPLE.encode())
    assert parse_settings(raw)["Highlights2012"] == -87


def test_classifier():
    c = Classifier()
    assert c.classify(["Sofia Quinces"], [], [], "")[0] == ["xv_anos"]
    assert c.classify(["Laura 15s"], [], [], "")[0] == ["xv_anos"]
    assert c.classify(["Lucas 2 meses"], [], [], "")[0] == ["bebe"]
    assert c.classify(["Cliente"], ["Bodas"], [], "")[0] == ["boda"]
    assert c.classify([], [], [], "/Trabajos/Quinceaños/RAW/IMG_1.ARW")[0] == ["xv_anos"]
    assert c.classify(["Ana"], ["Sesiones Navideñas"], [], "/Trabajos/Sesion Familiar/1.ARW")[0] == ["navidad"]
    assert c.classify(["Ana"], [], [], "")[0] == ["sin_clasificar"]


def test_normalize_step():
    assert normalize_step("Importar (11/12/26 11:40:01 a.m.)") is None
    assert normalize_step("Publicar - Galería") is None
    assert normalize_step("Máscara 1: Actualizar ajuste de exposición") == "Máscara: Actualizar ajuste de exposición"
