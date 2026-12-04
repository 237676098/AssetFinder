from assetfinder.core.db import Database


def test_initialize_creates_tables(tmp_path):
    db = Database(tmp_path / "a.db")
    db.initialize()
    with db.connect() as conn:
        names = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"workspaces", "assets", "asset_files", "settings"} <= names