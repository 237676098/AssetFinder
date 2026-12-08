import os
import threading

from fastapi.testclient import TestClient
from PIL import Image

from assetfinder.app import create_app
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.fingerprint import asset_id
from assetfinder.indexing.pipeline import IndexPipeline, IndexStatus, ScanSummary
from assetfinder.indexing.runner import IndexRunner


def _pipeline(settings, db, events=None):
    events = events if events is not None else []
    return IndexPipeline(db, settings, lambda event_type, payload: events.append((event_type, payload)))


def test_scan_indexes_mixed_assets(settings, db, sample_tree):
    events = []
    pipeline = _pipeline(settings, db, events)
    ws = add_workspace(db, str(sample_tree))
    summary = pipeline.scan_workspace(ws.id)
    assert summary.discovered == 4
    assert summary.added == 4 and summary.failed == 0
    with db.connect() as conn:
        rows = conn.execute("select kind, status from assets order by kind").fetchall()
    assert [(row["kind"], row["status"]) for row in rows] == [
        ("apng", "ready"),
        ("image", "ready"),
        ("image", "ready"),
        ("spine", "ready"),
    ]
    assert any(event_type == "index_progress" for event_type, _ in events)


def test_rescan_does_not_reprocess_unchanged(settings, db, sample_tree):
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    pipeline.scan_workspace(ws.id)
    summary = pipeline.scan_workspace(ws.id)
    assert summary.added == 0 and summary.updated == 0 and summary.deleted == 0


def test_cocos_prefab_sets_premultiplied_alpha(settings, db, sample_tree):
    import json

    skeleton = sample_tree / "hero.json"
    (sample_tree / "hero.json.meta").write_text(
        json.dumps({"uuid": "hero-uuid"}), encoding="utf-8"
    )
    (sample_tree / "scene.prefab").write_text(
        json.dumps(
            [
                {
                    "__type__": "sp.Skeleton",
                    "premultipliedAlpha": True,
                    "_N$skeletonData": {"__uuid__": "hero-uuid"},
                }
            ]
        ),
        encoding="utf-8",
    )
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    pipeline.scan_workspace(ws.id)
    with db.connect() as conn:
        raw = conn.execute(
            "select meta from assets where kind = 'spine'"
        ).fetchone()[0]
    assert json.loads(raw)["premultiplied_alpha"] is True


def test_modified_file_is_updated(settings, db, sample_tree):
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    pipeline.scan_workspace(ws.id)
    path = sample_tree / "a.png"
    later = path.stat().st_mtime + 5
    os.utime(path, (later, later))
    summary = pipeline.scan_workspace(ws.id)
    assert summary.updated == 1


def test_deleted_file_removes_record_and_thumbnail(settings, db, sample_tree):
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    pipeline.scan_workspace(ws.id)
    path = sample_tree / "a.png"
    thumb = settings.thumbnails_dir / f"{asset_id(ws.id, path)}.webp"
    assert thumb.exists()
    path.unlink()
    summary = pipeline.scan_workspace(ws.id)
    assert summary.deleted == 1
    assert not thumb.exists()
    with db.connect() as conn:
        assert conn.execute("select count(*) from assets").fetchone()[0] == 3


def test_corrupt_image_recorded_as_error_without_aborting(settings, db, sample_tree):
    (sample_tree / "bad.png").write_bytes(b"not an image")
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    summary = pipeline.scan_workspace(ws.id)
    assert summary.discovered == 5
    assert summary.failed == 1
    with db.connect() as conn:
        rows = conn.execute("select status from assets").fetchall()
    assert [row["status"] for row in rows].count("ready") == 4
    assert [row["status"] for row in rows].count("error") == 1


def test_spine_without_atlas_is_incomplete(settings, db, tmp_path):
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
    summary = pipeline.scan_workspace(ws.id)
    assert summary.discovered == 1
    with db.connect() as conn:
        row = conn.execute("select kind, status from assets").fetchone()
    assert (row["kind"], row["status"]) == ("spine", "incomplete")


def test_preview_endpoint_rejects_path_outside_workspace(settings, db, sample_tree, tmp_path):
    pipeline = _pipeline(settings, db)
    ws = add_workspace(db, str(sample_tree))
    pipeline.scan_workspace(ws.id)
    target = asset_id(ws.id, sample_tree / "b.jpg")
    outside = tmp_path / "outside.jpg"
    Image.new("RGB", (8, 8), "white").save(outside)
    with db.connect() as conn:
        conn.execute("update assets set primary_path = ? where id = ?", (str(outside), target))
    client = TestClient(create_app(settings))
    response = client.get(
        f"/api/assets/{target}/preview",
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 403


def test_runner_does_not_block_and_coalesces_requests():
    release = threading.Event()

    class SlowPipeline:
        def scan_workspace(self, workspace_id):
            release.wait(5)
            return ScanSummary(workspace_id, 1, 1, 0, 0, 0)

        def status(self):
            return IndexStatus(True, False, None, 0, 0)

        def pause(self):
            pass

        def resume(self):
            pass

    runner = IndexRunner(SlowPipeline())
    assert runner.request_scan("w") is True
    assert runner.status().running is True
    assert runner.request_scan("w") is False
    release.set()
    runner.shutdown()