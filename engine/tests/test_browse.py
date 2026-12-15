from assetfinder.core.assets_store import list_asset_cards
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from support import scan_workspace_sync


def test_browse_filters_and_pagination(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)

    first, total = list_asset_cards(
        db, kinds=frozenset({"image"}), workspace_id=None, only_ready=False, offset=0, limit=1
    )
    second, second_total = list_asset_cards(
        db, kinds=frozenset({"image"}), workspace_id=None, only_ready=False, offset=1, limit=1
    )
    assert total == 2 and second_total == 2
    assert len(first) == 1 and len(second) == 1
    assert first[0].id != second[0].id

    spine, spine_total = list_asset_cards(
        db, kinds=frozenset({"spine"}), workspace_id=ws.id, only_ready=True, offset=0, limit=10
    )
    assert spine_total == 1 and spine[0].kind == "spine"


def test_browse_supports_multiple_kinds(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)

    cards, total = list_asset_cards(
        db,
        kinds=frozenset({"image", "spine"}),
        workspace_id=None,
        only_ready=False,
        offset=0,
        limit=10,
    )
    assert total >= 3
    assert {card.kind for card in cards} <= {"image", "spine"}


def test_size_filter_uses_long_edge(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda event_type, payload: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)

    cards, total = list_asset_cards(
        db,
        kinds=None,
        workspace_id=None,
        only_ready=False,
        offset=0,
        limit=10,
        min_size=64,
        max_size=64,
    )
    assert total == 2
    assert {card.display_name for card in cards} == {"a", "b"}