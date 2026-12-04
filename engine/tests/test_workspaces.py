import pytest
from fastapi.testclient import TestClient

from assetfinder.app import create_app
from assetfinder.core.db import Database
from assetfinder.core.workspaces import (
    WorkspaceError,
    add_workspace,
    delete_workspace,
    get_workspace,
    list_workspaces,
    update_workspace,
)


def test_add_and_list_workspace(db, tmp_path):
    ws = add_workspace(db, str(tmp_path))
    assert [w.id for w in list_workspaces(db)] == [ws.id]
    assert ws.enabled is True


def test_duplicate_path_rejected(db, tmp_path):
    add_workspace(db, str(tmp_path))
    with pytest.raises(WorkspaceError):
        add_workspace(db, str(tmp_path))


def test_nested_workspace_rejected(db, tmp_path):
    parent = tmp_path / "assets"
    parent.mkdir()
    child = parent / "ui"
    child.mkdir()
    add_workspace(db, str(parent))
    with pytest.raises(WorkspaceError):
        add_workspace(db, str(child))


def test_containing_workspace_rejected(db, tmp_path):
    parent = tmp_path / "assets"
    parent.mkdir()
    child = parent / "ui"
    child.mkdir()
    add_workspace(db, str(child))
    with pytest.raises(WorkspaceError):
        add_workspace(db, str(parent))


def test_missing_path_rejected(db, tmp_path):
    with pytest.raises(WorkspaceError):
        add_workspace(db, str(tmp_path / "absent"))


def test_disable_keeps_row(db, tmp_path):
    ws = add_workspace(db, str(tmp_path))
    assert update_workspace(db, ws.id, enabled=False).enabled is False
    assert get_workspace(db, ws.id).enabled is False


def test_delete_cascades_assets(db, tmp_path):
    ws = add_workspace(db, str(tmp_path))
    with db.connect() as conn:
        conn.execute(
            "insert into assets (id, workspace_id, kind, primary_path, related_paths,"
            " display_name, status, fingerprint, caption, indexed_at)"
            " values ('a', ?, 'image', 'x', '[]', 'x', 'ready', 'f', '', 0)",
            (ws.id,),
        )
    delete_workspace(db, ws.id)
    with db.connect() as conn:
        assert conn.execute("select count(*) from assets").fetchone()[0] == 0


def test_api_add_and_list(settings, tmp_path):
    Database(settings.db_path).initialize()
    client = TestClient(create_app(settings))
    headers = {"X-AssetFinder-Token": settings.token}
    created = client.post("/api/workspaces", json={"path": str(tmp_path)}, headers=headers)
    assert created.status_code == 200
    listed = client.get("/api/workspaces", headers=headers)
    assert listed.status_code == 200
    assert [w["id"] for w in listed.json()] == [created.json()["id"]]


def test_api_overlap_returns_readable_error(settings, tmp_path):
    Database(settings.db_path).initialize()
    nested = tmp_path / "nested"
    nested.mkdir()
    client = TestClient(create_app(settings))
    headers = {"X-AssetFinder-Token": settings.token}
    assert client.post("/api/workspaces", json={"path": str(tmp_path)}, headers=headers).status_code == 200
    r = client.post("/api/workspaces", json={"path": str(nested)}, headers=headers)
    assert r.status_code == 400
    assert r.json()["detail"]["code"] == "workspace_error"