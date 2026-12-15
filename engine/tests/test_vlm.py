import threading

from assetfinder.app import create_app
from assetfinder.core.assets_store import list_vlm_candidates, set_asset_vlm
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from assetfinder.models.manifest import ModelFile, ModelManifest
from assetfinder.vlm import annotator
from assetfinder.vlm.annotator import (
    PROMPT,
    VLM_VERSION,
    merge_annotation,
    normalize_annotation,
)
from assetfinder.vlm.manager import VlmManager
from assetfinder.vlm.runner import VlmAnnotateService
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from support import scan_workspace_sync


def test_prepare_image_upscales_small_assets():
    image = Image.new("RGBA", (64, 40), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((0, 0, 63, 39), fill=(220, 40, 40, 255))
    prepared = annotator._prepare_image(image)
    assert prepared.size == (annotator.MAX_IMAGE_SIZE, annotator.MAX_IMAGE_SIZE)
    pixels = prepared.load()
    min_x = min(
        x
        for y in range(0, prepared.height, 8)
        for x in range(0, prepared.width, 8)
        if pixels[x, y][0] > 180 and pixels[x, y][1] < 100
    )
    max_x = max(
        x
        for y in range(0, prepared.height, 8)
        for x in range(0, prepared.width, 8)
        if pixels[x, y][0] > 180 and pixels[x, y][1] < 100
    )
    assert max_x - min_x > 400


def test_prompt_formats_and_normalizes_annotation():
    assert "已知结构信息" in PROMPT.format(hints="hero.json")
    data = normalize_annotation(
        {
            "subject": "冰箱",
            "category": ["家具", "家电"],
            "placement": ["floor", "bogus"],
            "affordance": ["可摆放"],
            "colors": ["粉色"],
            "caption_zh": "一个粉色冰箱",
            "tags": ["冰箱", "厨房"],
            "confidence": 1.4,
        }
    )
    assert data["placement"] == ["floor"]
    assert data["confidence"] == 1.0


def test_merge_annotation_into_facets():
    meta = {"facets": {"placement": ["floor"], "category": ["家具"]}}
    annotation = normalize_annotation(
        {
            "placement": ["wall"],
            "category": ["装饰"],
            "colors": ["蓝色"],
            "caption_zh": "蓝色墙饰",
            "tags": ["挂画"],
            "confidence": 0.9,
        }
    )
    merged = merge_annotation(meta, annotation)
    assert merged["vlm_version"] == VLM_VERSION
    assert merged["facets"]["placement"] == ["wall"]
    assert merged["facets"]["category"] == ["装饰"]
    assert merged["facets"]["source"] == "vlm"


def test_annotation_drops_ambiguous_placement():
    annotation = normalize_annotation(
        {
            "placement": ["floor", "wall", "ceiling", "hanging"],
            "confidence": 0.9,
        }
    )
    assert annotation["placement"] == []


def test_merge_without_placement_keeps_visual_facets():
    meta = {"facets": {"placement": ["wall"]}}
    annotation = normalize_annotation(
        {
            "placement": ["floor", "wall", "ceiling"],
            "caption_zh": "一个卡通风格的香蕉",
            "confidence": 0.9,
        }
    )
    merged = merge_annotation(meta, annotation)
    assert merged["facets"]["placement"] == ["wall"]


def test_vlm_status_api(settings):
    client = TestClient(create_app(settings))
    response = client.get(
        "/api/vlm/status", headers={"X-AssetFinder-Token": settings.token}
    )
    assert response.status_code == 200
    assert response.json()["state"] == "missing"
    assert response.json()["runtime"] == "stopped"


def test_annotate_posts_image_and_parses_json(settings, db, sample_tree, monkeypatch):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    record = list_vlm_candidates(db, VLM_VERSION)[0]
    monkeypatch.setattr(annotator, "_image_bytes", lambda record, settings: b"png")
    seen = {}

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": '```json\n{"subject":"冰箱","placement":["floor"],'
                            '"category":["家具"],"caption_zh":"粉色冰箱","tags":["冰箱"],'
                            '"confidence":0.9}\n```'
                        }
                    }
                ]
            }

    def fake_post(url, json, headers, timeout):
        seen["url"] = url
        seen["headers"] = headers
        seen["payload"] = json
        return Response()

    monkeypatch.setattr(annotator.httpx, "post", fake_post)
    annotation, caption = annotator.annotate(
        "http://127.0.0.1:9000", "secret", record, settings
    )
    assert annotation["placement"] == ["floor"]
    assert "粉色冰箱" in caption and "冰箱" in caption
    assert seen["payload"]["messages"][0]["content"][1]["image_url"]["url"].startswith(
        "data:image/png;base64,"
    )


def test_vlm_candidate_selection_and_persist(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    candidates = list_vlm_candidates(db, VLM_VERSION)
    assert candidates
    record = candidates[0]
    set_asset_vlm(db, record.id, {"vlm_version": VLM_VERSION}, "标注", VLM_VERSION, 0.8)
    remaining = list_vlm_candidates(db, VLM_VERSION)
    assert record.id not in {item.id for item in remaining}
    with db.connect() as conn:
        row = conn.execute(
            "select caption, vlm_version, vlm_confidence from assets where id = ?",
            (record.id,),
        ).fetchone()
    assert row["caption"] == "标注"
    assert row["vlm_version"] == VLM_VERSION
    assert row["vlm_confidence"] == 0.8


def test_annotate_without_candidates_reports_not_started(settings, monkeypatch):
    from types import SimpleNamespace

    app = create_app(settings)
    monkeypatch.setattr(app.state.vlm_manager, "status", lambda: SimpleNamespace(state="ready"))
    response = TestClient(app).post(
        "/api/vlm/annotate",
        json={},
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 200
    assert response.json() == {"started": False, "reason": "no_candidates"}

def _vlm_manifest() -> ModelManifest:
    return ModelManifest(
        id="test-vlm",
        name="Test VLM",
        version="1.0.0",
        files=(
            ModelFile(
                name="model.gguf",
                size=4,
                sha256="0" * 64,
                urls=("http://example.invalid/model.gguf",),
            ),
            ModelFile(
                name="mmproj.gguf",
                size=4,
                sha256="0" * 64,
                urls=("http://example.invalid/mmproj.gguf",),
            ),
        ),
    )


class _FakeDownloader:
    def __init__(self, settings, manifest):
        self._settings = settings
        self._manifest = manifest

    def download(self, task, on_progress):
        for index, item in enumerate(self._manifest.files):
            path = self._settings.models_dir / self._manifest.id / item.name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fake")
            on_progress(index, 4)
        return self._settings.models_dir / self._manifest.id


class _FakeAnnotateManager:
    def __init__(self, error=None):
        self._error = error

    def wait_until_ready(self, task):
        if self._error is not None:
            raise self._error
        return "http://127.0.0.1:1"

    def api_key(self):
        return "key"


def test_vlm_prepare_downloads_model(settings, task_center):
    manifest = _vlm_manifest()
    manager = VlmManager(
        settings,
        task_center,
        manifest=manifest,
        downloader_factory=lambda models_dir, m: _FakeDownloader(settings, m),
    )
    ctx = manager.prepare(force_download=True)
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 5)
    task = next(
        t for t in task_center.snapshot()["recent"] if t["id"] == ctx.id
    )
    assert task["state"] == "succeeded"
    assert manager.status().state == "ready"


def test_annotate_creates_task_and_reports_progress(
    settings, db, sample_tree, task_center, monkeypatch
):
    pipeline = IndexPipeline(db, settings, lambda *_: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    annotation = normalize_annotation({"caption_zh": "测试标注", "confidence": 0.9})
    monkeypatch.setattr(
        "assetfinder.vlm.runner.annotate", lambda *args: (annotation, "测试标注")
    )
    service = VlmAnnotateService(
        db, settings, _FakeAnnotateManager(), task_center
    )
    started, task_id = service.start(None, 10)
    assert started and task_id
    assert task_center.wait_until_terminal(task_id, 10)
    task = next(
        t for t in task_center.snapshot()["recent"] if t["id"] == task_id
    )
    assert task["state"] == "succeeded"
    assert task["phase"] == "flush"
    assert task["total"] == 4
    assert task["done"] == 4
    assert task["failed"] == 0


def test_annotate_can_be_canceled(
    settings, db, sample_tree, task_center, monkeypatch
):
    pipeline = IndexPipeline(db, settings, lambda *_: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    reached = threading.Event()
    release = threading.Event()
    annotation = normalize_annotation({"caption_zh": "x", "confidence": 0.9})

    def slow_annotate(*args):
        reached.set()
        release.wait(2)
        return annotation, "x"

    monkeypatch.setattr("assetfinder.vlm.runner.annotate", slow_annotate)
    service = VlmAnnotateService(
        db, settings, _FakeAnnotateManager(), task_center
    )
    started, task_id = service.start(None, 10)
    assert started and task_id
    assert reached.wait(5)
    task_center.cancel(task_id)
    release.set()
    assert task_center.wait_until_terminal(task_id, 10)
    task = next(
        t for t in task_center.snapshot()["recent"] if t["id"] == task_id
    )
    assert task["state"] == "canceled"


def test_annotate_runtime_failure_marks_task_failed(
    settings, db, sample_tree, task_center
):
    pipeline = IndexPipeline(db, settings, lambda *_: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    service = VlmAnnotateService(
        db,
        settings,
        _FakeAnnotateManager(RuntimeError("boom")),
        task_center,
    )
    started, task_id = service.start(None, 10)
    assert started and task_id
    assert task_center.wait_until_terminal(task_id, 10)
    task = next(
        t for t in task_center.snapshot()["recent"] if t["id"] == task_id
    )
    assert task["state"] == "failed"
    assert "boom" in task["error"]
