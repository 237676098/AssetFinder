import pytest

from assetfinder.core.db import Database


def test_initialize_creates_tables(tmp_path):
    db = Database(tmp_path / "a.db")
    db.initialize()
    with db.connect() as conn:
        names = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"workspaces", "assets", "asset_files", "settings"} <= names


def test_initialize_creates_vector_tables(tmp_path):
    db = Database(tmp_path / "a.db")
    db.initialize()
    with db.connect() as conn:
        assert conn.execute("select vec_version()").fetchone()[0].startswith("v")
        names = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type = 'table'"
            )
        }
    assert {"asset_vectors", "caption_vectors"} <= names


def test_connect_fails_loudly_when_extension_cannot_load(tmp_path, monkeypatch):
    import assetfinder.core.db as db_module

    def fail(_conn):
        raise RuntimeError("extension load failed")

    monkeypatch.setattr(db_module.sqlite_vec, "load", fail)
    database = Database(tmp_path / "a.db")
    with pytest.raises(RuntimeError, match="extension load failed"):
        with database.connect():
            pass