from lightroom_style_mcp import config, memory
from lightroom_style_mcp.catalog import Photo


class FakeCatalog:
    def __init__(self, path, photos):
        self.path, self._photos = path, photos

    def photos(self):
        return self._photos

    def history_all(self, ids):
        return {i: [{"nombre": "Exposición", "valor": "1", "cambio": "1", "_raw": "s = { Exposure2012 = 0 }"}] for i in ids}


def photo(n, exposure=1, edited=True, collection="Boda Ejemplo"):
    return Photo(n, f"g{n}", f"{n}.ARW", f"/x/{n}.ARW", "RAW", None, None, None, None,
                 collections=[collection], has_edits=edited, settings_raw=f"s = {{ Exposure2012 = {exposure} }}")


def setup_home(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "HOME", tmp_path)
    monkeypatch.setattr(config, "PROFILE_FILE", tmp_path / "perfil_estilo.json")
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.json")


def test_memory_survives_empty_catalog_and_updates(monkeypatch, tmp_path):
    setup_home(monkeypatch, tmp_path)
    memory.learn(FakeCatalog("a", [photo(i) for i in range(4)]))
    prof = memory.learn(FakeCatalog("a", []))
    assert prof["categorias"]["boda"]["fotos"] == 4
    # editar de nuevo actualiza, no duplica; restablecer una foto la olvida
    prof = memory.learn(FakeCatalog("a", [photo(i, exposure=2) for i in range(3)] + [photo(3, edited=False)]))
    assert prof["categorias"]["boda"]["fotos"] == 3
    assert prof["categorias"]["boda"]["ajustes"]["Exposure"]["final"]["mediana"] == 2


def test_previous_profile_becomes_base(monkeypatch, tmp_path):
    setup_home(monkeypatch, tmp_path)
    config.save_profile({"catalogo": "viejo", "fotos_analizadas": 84, "general": {"fotos": 84},
                         "categorias": {"xv_anos": {"fotos": 80}, "boda": {"fotos": 4}}})
    prof = memory.learn(FakeCatalog("nuevo", []))
    assert prof["categorias"]["xv_anos"]["fotos"] == 80
    prof = memory.learn(FakeCatalog("nuevo", [photo(i) for i in range(5)]))
    assert prof["categorias"]["xv_anos"]["origen"] == "perfil_base"
    assert prof["categorias"]["boda"]["fotos"] == 5 and "origen" not in prof["categorias"]["boda"]
