import json

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from assetfinder.app import create_app
from assetfinder.core.assets_store import list_vlm_candidates, set_asset_vlm
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from assetfinder.vlm import annotator
from assetfinder.vlm.annotator import (
    PROMPT,
    VLM_VERSION,
    merge_annotation,
    normalize_annotation,
)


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
    pipeline.scan_workspace(ws.id)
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
    pipeline.scan_workspace(ws.id)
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