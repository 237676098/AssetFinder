import threading

from assetfinder.app import create_app
from assetfinder.core.tasks import TaskSpec
from fastapi.testclient import TestClient


def test_activity_snapshot_and_controls(settings):
    app = create_app(settings)
    release = threading.Event()

    def worker(task):
        task.enter_stage("process")
        task.set_total(10)
        task.set_progress(3, 10)
        task.checkpoint()
        release.wait(2)

    ctx = app.state.tasks.submit(
        TaskSpec(
            kind="index_scan",
            subject_name="样例",
            trigger="manual",
            worker=worker,
            can_pause=True,
        )
    )
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}

    snap = client.get("/api/activity", headers=headers).json()
    assert snap["active"][0]["id"] == ctx.id
    assert snap["active"][0]["phase"] == "process"
    assert snap["active"][0]["done"] == 3

    assert client.post(f"/api/activity/{ctx.id}/pause", headers=headers).status_code == 200
    assert client.post(f"/api/activity/{ctx.id}/resume", headers=headers).status_code == 200
    assert client.post(f"/api/activity/{ctx.id}/cancel", headers=headers).status_code == 200
    release.set()
    assert app.state.tasks.wait_until_terminal(ctx.id, 2)
    app.state.tasks.shutdown()


def test_unknown_task_and_unsupported_action(settings):
    app = create_app(settings)
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}
    assert client.post("/api/activity/nope/pause", headers=headers).status_code == 404
    ctx = app.state.tasks.submit(
        TaskSpec(kind="model_prepare", worker=lambda task: None, can_pause=False)
    )
    assert app.state.tasks.wait_until_terminal(ctx.id, 2)
    assert client.post(f"/api/activity/{ctx.id}/pause", headers=headers).status_code == 409
    app.state.tasks.shutdown()