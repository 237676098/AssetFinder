import pytest
from fastapi.testclient import TestClient
from PIL import Image

from assetfinder.app import create_app
from assetfinder.core.assets_store import list_asset_cards, set_asset_vlm
from assetfinder.core.vector_store import VectorRow, VectorStore
from assetfinder.core.workspaces import add_workspace, update_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from assetfinder.search.service import (
    SearchFilters,
    SearchRequest,
    combine_vectors,
    search_assets,
)
from support import scan_workspace_sync


def _basis(index: int) -> list[float]:
    vector = [0.0] * 512
    vector[index] = 1.0
    return vector


def _seed_vectors(settings, db, store, tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(tree))
    scan_workspace_sync(pipeline, db, ws.id)
    cards, _ = list_asset_cards(
        db, kinds=None, workspace_id=ws.id, only_ready=False, offset=0, limit=100
    )
    ids = {card.display_name: card.id for card in cards}
    store.upsert(
        [
            VectorRow(ids["a"], ws.id, "image", "ready", _basis(0)),
            VectorRow(ids["b"], ws.id, "image", "ready", _basis(1)),
            VectorRow(ids["anim"], ws.id, "apng", "ready", _basis(2)),
            VectorRow(ids["hero"], ws.id, "spine", "ready", _basis(3)),
        ]
    )
    return ws, ids


def test_text_search_returns_semantic_order(settings, db, sample_tree, fake_embedder, vector_store):
    _, ids = _seed_vectors(settings, db, vector_store, sample_tree)
    fake_embedder.text_vectors["蓝色"] = _basis(1)
    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest("蓝色", None, 0.0, SearchFilters(), limit=10, offset=0),
    )
    assert page.semantic is True
    assert page.items[0].id == ids["b"]


def test_caption_vectors_boost_candidates(settings, db, sample_tree, fake_embedder, vector_store):
    ws, ids = _seed_vectors(settings, db, vector_store, sample_tree)
    captions = VectorStore(db, "caption_vectors")
    captions.upsert([VectorRow(ids["a"], ws.id, "image", "ready", _basis(5))])
    fake_embedder.text_vectors["墙面"] = _basis(5)
    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest("墙面", None, 0.0, SearchFilters(), limit=10, offset=0),
        caption_vectors=captions,
    )
    assert page.items[0].id == ids["a"]


def test_two_char_chinese_keyword_hits(settings, db, tmp_path, fake_embedder, vector_store):
    tree = tmp_path / "keyword"
    tree.mkdir()
    Image.new("RGB", (16, 16), "green").save(tree / "木箱.png")
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(tree))
    scan_workspace_sync(pipeline, db, ws.id)
    cards, _ = list_asset_cards(db, kinds=None, workspace_id=ws.id, only_ready=False, offset=0, limit=10)
    asset = cards[0]
    vector_store.upsert([VectorRow(asset.id, ws.id, "image", "ready", _basis(0))])
    set_asset_vlm(db, asset.id, asset.meta, "木箱 道具", "test-vlm", 0.9)
    fake_embedder.default = _basis(1)

    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest("木箱", None, 0.0, SearchFilters(), limit=10, offset=0),
    )
    hit = next(item for item in page.items if item.id == asset.id)
    assert hit.score is not None and hit.score >= 0.3


def test_stale_vector_status_is_filtered_by_assets(
    settings, db, sample_tree, fake_embedder, vector_store
):
    _, ids = _seed_vectors(settings, db, vector_store, sample_tree)
    with db.connect() as conn:
        conn.execute("update assets set status = 'error' where id = ?", (ids["a"],))
    fake_embedder.text_vectors["蓝色"] = _basis(0)

    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest("蓝色", None, 0.0, SearchFilters(only_ready=True), limit=10, offset=0),
    )
    assert all(item.id != ids["a"] for item in page.items)


def test_stale_vector_kind_is_filtered_by_assets(
    settings, db, sample_tree, fake_embedder, vector_store
):
    _, ids = _seed_vectors(settings, db, vector_store, sample_tree)
    with db.connect() as conn:
        conn.execute("update assets set kind = 'spine' where id = ?", (ids["b"],))
    fake_embedder.text_vectors["蓝色"] = _basis(1)

    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest(
            "蓝色",
            None,
            0.0,
            SearchFilters(kinds=frozenset({"image"})),
            limit=10,
            offset=0,
        ),
    )
    assert all(item.id != ids["b"] for item in page.items)


def test_browse_without_query_uses_sqlite_pagination(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    page = search_assets(
        db, None, None, SearchRequest(None, None, 0.0, SearchFilters(), limit=2, offset=0)
    )
    assert len(page.items) <= 2
    assert page.total >= 4
    assert page.semantic is False


def test_filters_exclude_disabled_workspace(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    update_workspace(db, ws.id, enabled=False)
    page = search_assets(
        db, None, None, SearchRequest(None, None, 0.0, SearchFilters(), limit=10, offset=0)
    )
    assert page.total == 0


def test_combine_vectors_weights_and_norm():
    assert combine_vectors([1.0, 0.0], [0.0, 1.0], text_weight=0.5) == pytest.approx(
        [0.70710678, 0.70710678], abs=1e-6
    )
    assert combine_vectors([3.0, 4.0], [0.0, 1.0], text_weight=0.0) == pytest.approx(
        [0.6, 0.8]
    )


def test_semantic_unavailable_without_embedder(settings, db, sample_tree):
    page = search_assets(
        db, None, None, SearchRequest("火焰", None, 0.0, SearchFilters(), limit=10, offset=0)
    )
    assert page.semantic is False
    assert page.items == []


def test_search_api_serializes_thumb_url(settings, db, sample_tree, fake_embedder, vector_store):
    _seed_vectors(settings, db, vector_store, sample_tree)
    fake_embedder.text_vectors["蓝色"] = _basis(1)
    app = create_app(settings)
    app.state.vectors = vector_store
    app.state.embedder = fake_embedder
    client = TestClient(app)
    response = client.post(
        "/api/search",
        json={"query": "蓝色", "filters": {"kind": "all", "only_ready": False}},
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["semantic"] is True
    assert payload["items"][0]["thumb_url"].endswith("/thumb")

def test_keyword_search_works_without_embedder(settings, db, tmp_path):
    tree = tmp_path / "keyword_only"
    tree.mkdir()
    Image.new("RGB", (16, 16), "brown").save(tree / "木箱.png")
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(tree))
    scan_workspace_sync(pipeline, db, ws.id)
    cards, _ = list_asset_cards(
        db, kinds=None, workspace_id=ws.id, only_ready=False, offset=0, limit=10
    )
    set_asset_vlm(db, cards[0].id, cards[0].meta, "木箱 道具", "test-vlm", 0.9)

    page = search_assets(
        db, None, None, SearchRequest("木箱", None, 0.0, SearchFilters(), limit=10, offset=0)
    )
    assert page.semantic is False
    assert page.items and page.items[0].id == cards[0].id


def test_filename_does_not_affect_keyword_recall(settings, db, tmp_path):
    tree = tmp_path / "filename_only"
    tree.mkdir()
    Image.new("RGB", (16, 16), "brown").save(tree / "木箱.png")
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(tree))
    scan_workspace_sync(pipeline, db, ws.id)

    page = search_assets(
        db, None, None, SearchRequest("木箱", None, 0.0, SearchFilters(), limit=10, offset=0)
    )
    assert page.items == []


def test_multi_kind_filter_returns_only_requested_kinds(
    settings, db, sample_tree, fake_embedder, vector_store
):
    _seed_vectors(settings, db, vector_store, sample_tree)
    fake_embedder.text_vectors["蓝色"] = _basis(1)
    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest(
            "蓝色",
            None,
            0.0,
            SearchFilters(kinds=frozenset({"spine", "apng"})),
            limit=10,
            offset=0,
        ),
    )
    assert {item.kind for item in page.items} <= {"spine", "apng"}


def test_size_filter_applies_to_semantic_candidates(
    settings, db, sample_tree, fake_embedder, vector_store
):
    _, ids = _seed_vectors(settings, db, vector_store, sample_tree)
    fake_embedder.text_vectors["任意"] = _basis(3)
    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest(
            "任意",
            None,
            0.0,
            SearchFilters(min_size=512),
            limit=10,
            offset=0,
        ),
    )
    assert [item.id for item in page.items] == [ids["hero"]]


def test_size_filter_excludes_unknown_dimensions(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    with db.connect() as conn:
        conn.execute(
            "update assets set width = null, height = null where kind = 'spine'"
        )

    cards, _ = list_asset_cards(
        db,
        kinds=None,
        workspace_id=None,
        only_ready=False,
        offset=0,
        limit=10,
        max_size=1024,
    )
    assert all(card.kind != "spine" for card in cards)


def test_search_api_accepts_kinds_and_size_filters(
    settings, db, sample_tree, fake_embedder, vector_store
):
    _seed_vectors(settings, db, vector_store, sample_tree)
    app = create_app(settings)
    app.state.vectors = vector_store
    app.state.embedder = fake_embedder
    client = TestClient(app)

    response = client.post(
        "/api/search",
        json={
            "query": "任意",
            "filters": {"kinds": ["spine"], "min_size": 512, "max_size": 512},
        },
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 200
    assert [item["kind"] for item in response.json()["items"]] == ["spine"]


def test_search_api_rejects_invalid_kind_and_size_range(
    settings, db, sample_tree
):
    client = TestClient(create_app(settings))
    headers = {"X-AssetFinder-Token": settings.token}

    invalid_kind = client.post(
        "/api/search",
        json={"query": "任意", "filters": {"kinds": ["png"]}},
        headers=headers,
    )
    assert invalid_kind.status_code == 400
    assert invalid_kind.json()["detail"]["code"] == "invalid_kind"

    invalid_range = client.post(
        "/api/search",
        json={"query": "任意", "filters": {"min_size": 512, "max_size": 64}},
        headers=headers,
    )
    assert invalid_range.status_code == 400
    assert invalid_range.json()["detail"]["code"] == "invalid_size_range"
