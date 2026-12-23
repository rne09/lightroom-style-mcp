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


def test_ai_edits_are_not_learned_until_you_retouch(monkeypatch, tmp_path):
    setup_home(monkeypatch, tmp_path)
    raw = "s = { Exposure2012 = 0 }"
    step = lambda n: {"nombre": n, "valor": "1", "cambio": "1", "_raw": raw}
    catalog = FakeCatalog("a", [photo(i) for i in range(5)])
    hist = {i: [step("Importar"), step("Exposición")] for i in range(3)}
    hist[3] = [step("Importar"), step(memory.PASO_IA), step("Exportar - Disco duro")]
    hist[4] = [step("Importar"), step(memory.PASO_IA), step("Sombras")]
    catalog.history_all = lambda ids: {i: hist[i] for i in ids}
    memory.learn(catalog)
    assert {e.photo.global_id for e in memory.recall()} == {"g0", "g1", "g2", "g4"}


def test_when_rules_only_for_chosen_categories(monkeypatch, tmp_path):
    setup_home(monkeypatch, tmp_path)
    config._write(tmp_path / "config.json", {"cuando_categorias": ["navidad"]})
    measured = []
    monkeypatch.setattr(memory.cuando, "medir", lambda p: measured.append(p.global_id))
    prof = memory.learn(FakeCatalog("a", [photo(i) for i in range(4)]
                                    + [photo(i, collection="Sesiones Navideñas") for i in range(4, 8)]))
    assert set(measured) == {"g4", "g5", "g6", "g7"}
    assert "cuando" in prof["categorias"]["navidad"] and "cuando" not in prof["categorias"]["boda"]
