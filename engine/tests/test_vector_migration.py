import shutil

from assetfinder.core.assets_store import count_assets_without_embeddings
from assetfinder.core.settings_store import get_str
from assetfinder.core.vector_store import VECTOR_STORE_VERSION, migrate_vector_store
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from support import scan_workspace_sync


def test_migrate_vector_store_clears_marks_and_removes_legacy(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda *_: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    with db.connect() as conn:
        conn.execute("update assets set embedding_version = 'old'")

    legacy = settings.data_dir / "lance"
    legacy.mkdir(exist_ok=True)
    (legacy / "manifest").write_text("x")

    migrate_vector_store(db, settings.data_dir)

    assert not legacy.exists()
    assert get_str(db, "vector_store_version") == VECTOR_STORE_VERSION
    assert count_assets_without_embeddings(db) == 4

    with db.connect() as conn:
        conn.execute("update assets set embedding_version = 'new'")
    migrate_vector_store(db, settings.data_dir)
    assert count_assets_without_embeddings(db) == 0


def test_migrate_vector_store_retries_legacy_cleanup_on_next_start(
    settings, db, monkeypatch
):
    legacy = settings.data_dir / "lance"
    legacy.mkdir()
    (legacy / "manifest").write_text("x")
    real_rmtree = shutil.rmtree

    def fail(_path):
        raise OSError("locked")

    monkeypatch.setattr(shutil, "rmtree", fail)
    migrate_vector_store(db, settings.data_dir)

    assert legacy.exists()
    assert get_str(db, "vector_store_version") == VECTOR_STORE_VERSION

    monkeypatch.setattr(shutil, "rmtree", real_rmtree)
    migrate_vector_store(db, settings.data_dir)
    assert not legacy.exists()
