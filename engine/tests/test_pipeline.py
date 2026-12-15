import os
import threading

from assetfinder.app import create_app
from assetfinder.core.tasks import TaskSpec
from assetfinder.core.workspaces import add_workspace, get_workspace
from assetfinder.indexing.fingerprint import asset_id
from assetfinder.indexing.pipeline import IndexPipeline
from fastapi.testclient import TestClient
from PIL import Image


def _pipeline(settings, db, events=None):
    events = events if events is not None else []
    return IndexPipeline(
        db, settings, lambda event_type, payload: events.append((event_type, payload))
    )


def run_index(center, pipeline, db, workspace_id):
    workspace = get_workspace(db, workspace_id)
    ctx = center.submit(
        TaskSpec(
            kind="index_scan",
            subject_id=workspace.id,
            subject_name=workspace.name,
            serial_group="index",
            dedupe_key=workspace.id,
            can_pause=True,
            can_cancel=True,
            worker=lambda task: pipeline.run(task, workspace),
        )
    )
    assert center.wait_until_terminal(ctx.id, 30)
    return ctx


def _task(center, task_id):
    snap = center.snapshot()
    return next(t for t in snap["recent"] + snap["active"] if t["id"] == task_id)


def test_scan_indexes_mixed_assets(settings, db, sample_tree, task_center):
    events = []
    pipeline = _pipeline(settings, db, events)
    ws = add_workspace(db, str(sample_tree))
    ctx = run_index(task_center, pipeline, db, ws.id)

    task = _task(task_center, ctx.id)
    assert task["state"] == "succeeded"
    assert task["total"] == 4 and task["failed"] == 0
    with db.connect() as conn:
        rows = conn.execute("select kind, status from assets order by kind").fetchall()
    assert [(row["kind"], row["status"]) for row in rows] == [
        ("apng", "ready"),
        ("image", "ready"),
        ("image", "ready"),
        ("spine", "ready"),
    ]
    assert any(event_type == "asset_changed" for event_type, _ in events)


def test_rescan_does_not_reprocess_unchanged(settings, db, sample_tree, task_center):
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    run_index(task_center, pipeline, db, ws.id)
    with db.connect() as conn:
        before = {
            row["id"]: row["indexed_at"]
            for row in conn.execute("select id, indexed_at from assets")
        }

    run_index(task_center, pipeline, db, ws.id)
    with db.connect() as conn:
        after = {
            row["id"]: row["indexed_at"]
            for row in conn.execute("select id, indexed_at from assets")
        }
    assert before == after


def test_spine_defaults_to_straight_alpha(settings, db, sample_tree, task_center):
    import json

    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    run_index(task_center, pipeline, db, ws.id)
    with db.connect() as conn:
        raw = conn.execute("select meta from assets where kind = 'spine'").fetchone()[0]
    assert json.loads(raw)["premultiplied_alpha"] is False


def test_modified_file_is_updated(settings, db, sample_tree, task_center):
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    run_index(task_center, pipeline, db, ws.id)
    path = sample_tree / "a.png"
    with db.connect() as conn:
        before = conn.execute(
            "select indexed_at from assets where primary_path = ?", (str(path),)
        ).fetchone()[0]

    later = path.stat().st_mtime + 5
    os.utime(path, (later, later))
    run_index(task_center, pipeline, db, ws.id)
    with db.connect() as conn:
        after = conn.execute(
            "select indexed_at from assets where primary_path = ?", (str(path),)
        ).fetchone()[0]
    assert after > before


def test_deleted_file_removes_record_and_thumbnail(settings, db, sample_tree, task_center):
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    run_index(task_center, pipeline, db, ws.id)
    path = sample_tree / "a.png"
    thumb = settings.thumbnails_dir / f"{asset_id(ws.id, path)}.webp"
    assert thumb.exists()

    path.unlink()
    run_index(task_center, pipeline, db, ws.id)
    assert not thumb.exists()
    with db.connect() as conn:
        assert conn.execute("select count(*) from assets").fetchone()[0] == 3


def test_corrupt_image_recorded_as_error_without_aborting(
    settings, db, sample_tree, task_center
):
    (sample_tree / "bad.png").write_bytes(b"not an image")
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    ctx = run_index(task_center, pipeline, db, ws.id)

    task = _task(task_center, ctx.id)
    assert task["state"] == "succeeded"
    assert task["total"] == 5
    assert task["failed"] == 1
    with db.connect() as conn:
        rows = conn.execute("select status from assets").fetchall()
    assert [row["status"] for row in rows].count("ready") == 4
    assert [row["status"] for row in rows].count("error") == 1


def test_spine_without_atlas_is_incomplete(settings, db, tmp_path, task_center):
    import json

    root = tmp_path / "incomplete"
    root.mkdir()
    (root / "hero.json").write_text(
        json.dumps({"skeleton": {"version": "4.1.0"}, "animations": {"idle": {}}}),
        encoding="utf-8",
    )
    Image.new("RGBA", (16, 16), (255, 0, 0, 255)).save(root / "hero.png")
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(root))
    run_index(task_center, pipeline, db, ws.id)
    with db.connect() as conn:
        row = conn.execute("select kind, status from assets").fetchone()
    assert (row["kind"], row["status"]) == ("spine", "incomplete")


def test_preview_endpoint_rejects_path_outside_workspace(
    settings, db, sample_tree, tmp_path, task_center
):
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    run_index(task_center, pipeline, db, ws.id)
    target = asset_id(ws.id, sample_tree / "b.jpg")
    outside = tmp_path / "outside.jpg"
    Image.new("RGB", (8, 8), "white").save(outside)
    with db.connect() as conn:
        conn.execute(
            "update assets set primary_path = ? where id = ?", (str(outside), target)
        )
    client = TestClient(create_app(settings))
    response = client.get(
        f"/api/assets/{target}/preview",
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 403


def test_scan_reports_discover_phase(
    settings, db, tmp_path, monkeypatch, task_center
):
    import assetfinder.indexing.pipeline as pipeline_module

    pipeline = _pipeline(settings, db)
    workspace = add_workspace(db, str(tmp_path))
    seen = []

    def fake_discover(root, exclude_globs, **kwargs):
        seen.append(task_center.snapshot()["active"][0]["phase"])
        return []

    monkeypatch.setattr(pipeline_module, "discover_workspace", fake_discover)

    run_index(task_center, pipeline, db, workspace.id)
    assert seen == ["discover"]


def test_scan_reports_current_item_and_step(
    settings, db, sample_tree, task_center, monkeypatch
):
    pipeline = _pipeline(settings, db)
    workspace = add_workspace(db, str(sample_tree))
    reached = threading.Event()
    release = threading.Event()

    def slow_embed(record):
        reached.set()
        release.wait(2)
        return False

    monkeypatch.setattr(pipeline, "embed_asset", slow_embed)
    ctx = task_center.submit(
        TaskSpec(
            kind="index_scan",
            worker=lambda task: pipeline.run(task, workspace),
            can_pause=True,
        )
    )
    assert reached.wait(5)
    active = next(
        t for t in task_center.snapshot()["active"] if t["id"] == ctx.id
    )
    assert active["item"] == "a"
    assert active["step"] == "embed"
    release.set()
    assert task_center.wait_until_terminal(ctx.id, 10)


def test_scan_can_be_canceled(settings, db, sample_tree, task_center, monkeypatch):
    pipeline = _pipeline(settings, db)
    workspace = add_workspace(db, str(sample_tree))
    reached = threading.Event()
    release = threading.Event()

    def slow_embed(record):
        reached.set()
        release.wait(2)
        return False

    monkeypatch.setattr(pipeline, "embed_asset", slow_embed)
    ctx = task_center.submit(
        TaskSpec(
            kind="index_scan",
            worker=lambda task: pipeline.run(task, workspace),
            can_pause=True,
            can_cancel=True,
        )
    )
    assert reached.wait(5)
    task_center.cancel(ctx.id)
    release.set()
    assert task_center.wait_until_terminal(ctx.id, 10)
    assert _task(task_center, ctx.id)["state"] == "canceled"