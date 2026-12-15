from fastapi.testclient import TestClient

from assetfinder.app import create_app
from assetfinder.core.assets_store import list_asset_cards
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from support import scan_workspace_sync


def _seed(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    cards, _ = list_asset_cards(
        db, kinds=None, workspace_id=ws.id, only_ready=False, offset=0, limit=20
    )
    return {card.kind: card for card in cards}


def test_spine_files_are_served_with_path_token(settings, db, sample_tree):
    cards = _seed(settings, db, sample_tree)
    spine = next(card for card in cards.values() if card.kind == "spine")
    client = TestClient(create_app(settings))
    base = f"/api/assets/{spine.id}/spine/{settings.token}"

    skeleton = client.get(f"{base}/skeleton")
    assert skeleton.status_code == 200
    assert "json" in skeleton.headers["content-type"]

    atlas = client.get(f"{base}/atlas")
    assert atlas.status_code == 200
    assert "text/plain" in atlas.headers["content-type"]

    page = client.get(f"{base}/hero.png")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("image/")


def test_apng_preview_uses_animated_mime(settings, db, sample_tree):
    cards = _seed(settings, db, sample_tree)
    apng = next(card for card in cards.values() if card.kind == "apng")
    client = TestClient(create_app(settings))
    response = client.get(
        f"/api/assets/{apng.id}/preview",
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/apng")
