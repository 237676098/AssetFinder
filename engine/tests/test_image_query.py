import io
import time

from assetfinder.app import create_app
from assetfinder.core.assets_store import list_asset_cards
from assetfinder.core.lancedb_store import VectorRow
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from assetfinder.search.image_query import ImageQueryCache
from assetfinder.search.service import SearchFilters, SearchRequest, search_assets
from fastapi.testclient import TestClient
from PIL import Image
from support import scan_workspace_sync


def _basis(index: int) -> list[float]:
    vector = [0.0] * 512
    vector[index] = 1.0
    return vector


def _seed(settings, db, store, tree, with_b: bool = True):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(tree))
    scan_workspace_sync(pipeline, db, ws.id)
    cards, _ = list_asset_cards(db, kinds=None, workspace_id=ws.id, only_ready=False, offset=0, limit=100)
    ids = {card.display_name: card.id for card in cards}
    rows = [VectorRow(ids["a"], ws.id, "image", "ready", _basis(0))]
    if with_b:
        rows.append(VectorRow(ids["b"], ws.id, "image", "ready", _basis(1)))
    store.upsert(rows)
    return ws, ids


def _red_png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), "red").save(buffer, "PNG")
    return buffer.getvalue()


def test_upload_and_search_by_image(settings, db, sample_tree, fake_embedder, vector_store):
    _seed(settings, db, vector_store, sample_tree)
    fake_embedder.image_vector = _basis(0)
    app = create_app(settings)
    app.state.vectors = vector_store
    app.state.embedder = fake_embedder
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}

    uploaded = client.post(
        "/api/search/image",
        files={"file": ("red.png", _red_png(), "image/png")},
        headers=headers,
    )
    assert uploaded.status_code == 200
    query_id = uploaded.json()["image_query_id"]

    result = client.post(
        "/api/search",
        json={"image_query_id": query_id, "filters": {"kind": "all", "only_ready": False}},
        headers=headers,
    )
    assert result.status_code == 200
    assert result.json()["items"][0]["display_name"] == "a"


def test_reject_oversize_and_non_image(settings, db, sample_tree, fake_embedder):
    app = create_app(settings)
    app.state.embedder = fake_embedder
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}

    oversize = client.post(
        "/api/search/image",
        files={"file": ("big.png", b"\0" * (20 * 1024 * 1024 + 1), "image/png")},
        headers=headers,
    )
    assert oversize.status_code == 413

    invalid = client.post(
        "/api/search/image",
        files={"file": ("bad.png", b"not an image", "image/png")},
        headers=headers,
    )
    assert invalid.status_code == 400


def test_image_query_ttl_cleanup(tmp_path):
    cache = ImageQueryCache(tmp_path, ttl_seconds=0.01)
    query_id = cache.put(Image.new("RGB", (4, 4)))
    assert cache.get(query_id) is not None
    time.sleep(0.02)
    cache.cleanup()
    assert cache.get(query_id) is None


def test_similar_asset_returns_page(settings, db, sample_tree, fake_embedder, vector_store):
    _, ids = _seed(settings, db, vector_store, sample_tree)
    app = create_app(settings)
    app.state.vectors = vector_store
    app.state.embedder = fake_embedder
    client = TestClient(app)
    response = client.get(
        f"/api/assets/{ids['a']}/similar",
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 200
    assert response.json()["items"][0]["id"] == ids["a"]


def test_similar_respects_filters(settings, db, sample_tree, fake_embedder, vector_store):
    _, ids = _seed(settings, db, vector_store, sample_tree)
    app = create_app(settings)
    app.state.vectors = vector_store
    app.state.embedder = fake_embedder
    client = TestClient(app)

    filtered = client.get(
        f"/api/assets/{ids['a']}/similar",
        params={"kind": "spine"},
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert filtered.status_code == 200
    assert filtered.json()["items"] == []

    invalid = client.get(
        f"/api/assets/{ids['a']}/similar",
        params={"kind": "video"},
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert invalid.status_code == 400


def test_similar_without_vector_returns_409(settings, db, sample_tree, fake_embedder, vector_store):
    _, ids = _seed(settings, db, vector_store, sample_tree, with_b=False)
    app = create_app(settings)
    app.state.vectors = vector_store
    app.state.embedder = fake_embedder
    client = TestClient(app)
    response = client.get(
        f"/api/assets/{ids['b']}/similar",
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 409


def test_image_only_search_does_not_need_embedder(settings, db, sample_tree, vector_store):
    _, ids = _seed(settings, db, vector_store, sample_tree)
    page = search_assets(
        db,
        vector_store,
        None,
        SearchRequest(None, _basis(0), 0.0, SearchFilters(), limit=10, offset=0),
    )
    assert page.semantic is True
    assert page.items[0].id == ids["a"]