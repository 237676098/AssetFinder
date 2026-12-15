import threading
import time

import pytest
from assetfinder.app import create_app
from assetfinder.core.db import Database
from assetfinder.core.tasks import TaskSpec
from assetfinder.core.workspaces import (
    WorkspaceError,
    add_workspace,
    delete_workspace,
    get_workspace,
    list_workspaces,
    update_workspace,
)
from fastapi.testclient import TestClient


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


def test_api_add_starts_scan(settings, tmp_path, monkeypatch):
    Database(settings.db_path).initialize()
    app = create_app(settings)
    scanned = []
    monkeypatch.setattr(
        app.state.index_service,
        "request_scan",
        lambda workspace_id, trigger: scanned.append((workspace_id, trigger)),
    )
    client = TestClient(app)
    created = client.post(
        "/api/workspaces",
        json={"path": str(tmp_path)},
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert created.status_code == 200
    assert scanned == [(created.json()["id"], "workspace_added")]


def test_api_update_starts_scan(settings, db, tmp_path, monkeypatch):
    workspace = add_workspace(db, str(tmp_path))
    update_workspace(db, workspace.id, enabled=False)
    app = create_app(settings)
    scanned = []
    monkeypatch.setattr(
        app.state.index_service,
        "request_scan",
        lambda workspace_id, trigger: scanned.append((workspace_id, trigger)),
    )
    client = TestClient(app)
    response = client.patch(
        f"/api/workspaces/{workspace.id}",
        json={"enabled": True},
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 200
    assert scanned == [(workspace.id, "workspace_enabled")]


def test_api_manual_scan_returns_task(settings, tmp_path, monkeypatch):
    app = create_app(settings)
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}
    created = client.post(
        "/api/workspaces", json={"path": str(tmp_path)}, headers=headers
    ).json()

    def request_scan(workspace_id, trigger):
        return type("Task", (), {"id": "tsk_manual"})()

    monkeypatch.setattr(app.state.index_service, "request_scan", request_scan)
    response = client.post(f"/api/workspaces/{created['id']}/scan", headers=headers)
    assert response.status_code == 202
    assert response.json() == {"started": True, "task_id": "tsk_manual"}
    app.state.tasks.shutdown()


def test_api_delete_cancels_running_scan(settings, tmp_path, monkeypatch):
    app = create_app(settings)
    running = threading.Event()

    def request_scan(workspace_id, trigger):
        def worker(task):
            running.set()
            while True:
                task.checkpoint()
                time.sleep(0.01)

        return app.state.tasks.submit(
            TaskSpec(
                kind="index_scan",
                subject_id=workspace_id,
                worker=worker,
                can_cancel=True,
            )
        )

    monkeypatch.setattr(app.state.index_service, "request_scan", request_scan)
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}
    created = client.post(
        "/api/workspaces", json={"path": str(tmp_path)}, headers=headers
    ).json()
    assert running.wait(2)

    assert client.delete(f"/api/workspaces/{created['id']}", headers=headers).status_code == 200

    snap = app.state.tasks.snapshot()
    assert snap["active"] == []
    assert any(
        task["subject_id"] == created["id"] and task["state"] == "canceled"
        for task in snap["recent"]
    )
    app.state.tasks.shutdown()