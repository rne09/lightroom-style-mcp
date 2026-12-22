import sqlite3

from lightroom_style_mcp.catalog import EDITED_SQL


def test_freshly_imported_photos_are_not_edited():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE d (image, hasDevelopAdjustmentsEx)")
    con.execute("CREATE TABLE Adobe_libraryImageDevelopHistoryStep (image)")
    con.executemany("INSERT INTO d VALUES (?, ?)", [(1, 1), (2, 0), (3, -1), (4, -1)])
    con.executemany("INSERT INTO Adobe_libraryImageDevelopHistoryStep VALUES (?)", [(1,), (1,), (2,), (3,), (4,), (4,)])
    assert [r[0] for r in con.execute(f"SELECT image FROM d WHERE {EDITED_SQL}")] == [1, 4]
