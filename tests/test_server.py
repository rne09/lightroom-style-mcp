import json

from PIL import Image as PILImage

from lightroom_style_mcp import server
from lightroom_style_mcp.catalog import Photo
from lightroom_style_mcp.style import PhotoEdit

PROFILE = {"general": {}, "categorias": {"navidad": {"fotos": 3, "ajustes": {
    "Shadows": {"final": {"mediana": 40, "p25": 30, "p75": 50, "uso_pct": 100}}}}}}


def suggest(monkeypatch, image):
    p = Photo(1, "g1", "1.ARW", "/x/1.ARW", "RAW", None, None, None, None, has_edits=False, settings_raw="s = { }")
    monkeypatch.setattr(server, "_profile", lambda: PROFILE)
    monkeypatch.setattr(server, "cat", lambda: None)
    monkeypatch.setattr(server, "load_config", lambda: {"reglas": [
        {"regla": "general", "categoria": None}, {"regla": "de navidad", "categoria": "navidad"},
        {"regla": "de boda", "categoria": "boda"},
        {"regla": "escena oscura", "categoria": "navidad", "deducida": True}]})
    monkeypatch.setattr(server, "make_photo_edit", lambda c, i: PhotoEdit(p, [], ["navidad"], "conjunto"))
    monkeypatch.setattr(server.previews, "embedded_jpeg", lambda path: image)
    return server.suggest_edit(1)


def test_suggest_edit_shows_the_photo(monkeypatch):
    data, photo = suggest(monkeypatch, PILImage.new("RGB", (60, 40), "gray"))
    data = json.loads(data)
    assert data["ajustes"] == {"Shadows2012": 40}
    assert data["como_aplicar"] == server.MIRAR_ANTES
    assert data["reglas_del_fotografo"] == ["general", "de navidad"]
    assert data["guia_deducida"] == ["escena oscura"]
    assert json.loads(server.get_style("navidad", full=True))["guia_deducida"] == ["escena oscura"]
    assert isinstance(photo, server.Image)


def test_suggest_edit_warns_when_it_cannot_see(monkeypatch):
    _, note = suggest(monkeypatch, None)
    assert "sin mirarla" in note


def test_save_rule_once(monkeypatch):
    cfg = {}
    monkeypatch.setattr(server, "load_config", lambda: cfg)
    monkeypatch.setattr(server, "save_config", cfg.update)
    server.save_rule("cuidar el cabello")
    server.save_rule("cuidar el cabello ")
    server.save_rule("noche: abrir sombras", "navidad", deduced=True)
    assert cfg["reglas"] == [{"regla": "cuidar el cabello", "categoria": None},
                             {"regla": "noche: abrir sombras", "categoria": "navidad", "deducida": True}]
