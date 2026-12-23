import subprocess

from lightroom_style_mcp import publicar
from lightroom_style_mcp.catalog import Photo
from lightroom_style_mcp.style import PhotoEdit, _category_profile

# Partidos para que el propio control no los detecte en este archivo
RUTA = "/Us" + "ers/alguien/Pictures"
FOTO = "DS" + "C01234.ARW"
CORREO = "alguien" + "@correo.com"


def edit(n, collection="Zutana & Mengano"):
    p = Photo(n, f"g{n}", FOTO, f"{RUTA}/{FOTO}", "RAW", None, None, None, None, collections=[collection],
              has_edits=True, settings_raw=f"s = {{ Exposure2012 = {n}, Shadows2012 = 40 }}")
    return PhotoEdit(p, [], ["navidad"], "conjunto")


def test_summary_has_style_but_no_clients():
    edits = [edit(n) for n in (1, 2, 3)]
    perfil = {
        "catalogo": RUTA,
        "colecciones_por_categoria": {"navidad": {"Zutana & Mengano": 3}},
        "categorias": {"navidad": {**_category_profile(edits * 5), "origen": "perfil_base"}},
    }
    texto = publicar.resumen(perfil, edits, [
        {"regla": "cuidar el cabello", "categoria": None},
        {"regla": "abrir sombras", "categoria": "navidad", "deducida": True}])
    dichas, deducidas = texto.split("## Guía deducida de sus ediciones")
    assert "cuidar el cabello" in dichas and "abrir sombras" not in dichas
    assert "abrir sombras (solo navidad)" in deducidas
    assert "sesión reciente (3 fotos)" in texto and "trabajos anteriores (15 fotos)" in texto
    assert "| Exposure | 2 |" in texto
    privados = publicar.nombres_privados([perfil], [e.photo for e in edits], {})
    assert privados == {"zutana", "mengano"}
    assert publicar.revisar_texto(texto, privados) == []


def test_finds_private_data():
    privados = publicar.nombres_privados([], [], {"colecciones": {"Zútana XV años 2026": "xv_anos"}})
    assert privados == {"zutana"}  # el tipo de sesión y el año no identifican a nadie
    for malo in ("fotos de ZUTANA", "carpeta zutana_final", f"en {RUTA}", f"ver {FOTO}", f"escribe a {CORREO}"):
        assert publicar.revisar_texto(malo, privados), malo
    for bueno in ("los XV años", "zutanada", "bot@users.noreply.github.com"):
        assert not publicar.revisar_texto(bueno, privados), bueno


def test_checks_files_and_unpushed_commits(tmp_path):
    def git(*args, cwd=None):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args],
                       cwd=cwd or repo, check=True, capture_output=True)

    remoto, repo = tmp_path / "remoto", tmp_path / "repo"
    git("init", "--bare", "-b", "main", str(remoto), cwd=tmp_path)
    git("clone", str(remoto), str(repo), cwd=tmp_path)
    (repo / "a.md").write_text("hola")
    git("add", "."), git("commit", "-m", "uno"), git("push", "-u", "origin", "HEAD")
    assert publicar.revisar_repo(repo, {"zutana"}) == []
    # borrarlo después no basta: seguiría en el historial
    (repo / "a.md").write_text("@mcp.tool()")
    git("commit", "-am", "un decorador no es un correo")
    assert publicar.revisar_repo(repo, {"zutana"}) == []
    (repo / "a.md").write_text("hola Zutana")
    git("commit", "-am", "dos")
    (repo / "a.md").write_text("hola")
    git("commit", "-am", "tres")
    assert publicar.revisar_repo(repo, {"zutana"}) == ["commits sin subir: nombre privado «zutana»"]
    (repo / "b.jpg").write_bytes(b"x")
    assert any("b.jpg" in x for x in publicar.revisar_repo(repo, set()))
