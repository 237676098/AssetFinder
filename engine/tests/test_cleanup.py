from assetfinder.app import create_app
from assetfinder.core.assets_store import list_assets_of_workspace
from assetfinder.core.cleanup import delete_workspace_data
from assetfinder.core.lancedb_store import VectorRow
from assetfinder.core.workspaces import add_workspace, list_workspaces
from assetfinder.indexing.pipeline import IndexPipeline
from fastapi.testclient import TestClient
from support import scan_workspace_sync


def test_delete_workspace_data_removes_cache_not_source(
    settings, db, sample_tree, vector_store
):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)

    records = list_assets_of_workspace(db, ws.id)
    assert records
    first = records[0]
    vector_store.upsert(
        [VectorRow(first.id, ws.id, first.kind, first.status, [1.0] + [0.0] * 511)]
    )
    assert vector_store.search(
        [1.0] + [0.0] * 511, workspace_ids=None, kinds=None, only_ready=False, limit=10
    )
    for record in records:
        assert (settings.thumbnails_dir / record.thumbnail_key).exists()

    delete_workspace_data(db, ws.id, settings, vector_store)

    assert list_workspaces(db) == []
    assert list_assets_of_workspace(db, ws.id) == []
    assert list(settings.thumbnails_dir.iterdir()) == []
    assert vector_store.search(
        [1.0] + [0.0] * 511, workspace_ids=None, kinds=None, only_ready=False, limit=10
    ) == []
    assert (sample_tree / "a.png").exists()
    assert (sample_tree / "hero.json").exists()


def test_startup_scans_enabled_workspaces(settings, db, sample_tree, monkeypatch):
    ws = add_workspace(db, str(sample_tree))
    app = create_app(settings)
    calls = []
    monkeypatch.setattr(
        app.state.index_service,
        "request_scan",
        lambda workspace_id, trigger: calls.append((workspace_id, trigger)),
    )
    with TestClient(app):
        pass
    assert calls == [(ws.id, "startup")]