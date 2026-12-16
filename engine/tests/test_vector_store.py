import pytest

from assetfinder.core.vector_store import VectorRow, VectorStore


def _vector(axis: int) -> list[float]:
    values = [0.0] * 512
    values[axis] = 1.0
    return values


def test_upsert_search_replace_delete_and_get(db):
    store = VectorStore(db)
    store.upsert(
        [
            VectorRow("a", "w1", "image", "ready", _vector(0)),
            VectorRow("b", "w1", "spine", "incomplete", _vector(1)),
        ]
    )
    hits = store.search(
        _vector(0), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10
    )
    assert [hit.asset_id for hit in hits] == ["a", "b"]
    assert hits[0].score > hits[1].score

    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(2))])
    assert store.get_vector("a") == _vector(2)
    assert store.search(
        _vector(1), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10
    )[0].asset_id == "b"
    assert store.search(
        _vector(2), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10
    )[0].asset_id == "a"

    store.delete(["a"])
    assert store.get_vector("a") is None
    assert store.all_vectors() == {"b": _vector(1)}


def test_filters_multiple_kinds_and_workspaces(db):
    store = VectorStore(db)
    store.upsert(
        [
            VectorRow("a", "w1", "image", "ready", _vector(0)),
            VectorRow("b", "w2", "spine", "incomplete", _vector(0)),
            VectorRow("c", "w2", "image", "ready", _vector(1)),
        ]
    )
    assert [
        hit.asset_id
        for hit in store.search(
            _vector(0), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10
        )
    ] == ["a"]
    assert {
        hit.asset_id
        for hit in store.search(
            _vector(0), workspace_ids=None, kinds={"spine"}, only_ready=False, limit=10
        )
    } == {"b"}
    assert {
        hit.asset_id
        for hit in store.search(
            _vector(0),
            workspace_ids={"w1", "w2"},
            kinds={"image"},
            only_ready=True,
            limit=10,
        )
    } == {"a", "c"}


def test_search_limit_above_200_returns_all_rows(db):
    store = VectorStore(db)
    vector = _vector(0)
    store.upsert(
        [
            VectorRow(f"a{index:03d}", "w1", "image", "ready", vector)
            for index in range(205)
        ]
    )
    hits = store.search(
        vector, workspace_ids=None, kinds=None, only_ready=False, limit=250
    )
    assert len(hits) == 205
    assert {hit.asset_id for hit in hits} == {f"a{index:03d}" for index in range(205)}


def test_empty_workspace_set_and_remove_ids(db):
    store = VectorStore(db)
    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(0))])
    assert (
        store.search(
            _vector(0), workspace_ids=set(), kinds=None, only_ready=False, limit=10
        )
        == []
    )
    store.upsert([], remove_ids=["a"])
    assert store.get_vector("a") is None
    assert (
        store.search(
            _vector(0), workspace_ids=None, kinds=None, only_ready=False, limit=10
        )
        == []
    )


def test_invalid_table_name_is_rejected(db):
    with pytest.raises(ValueError):
        VectorStore(db, "assets")


def test_invalid_query_vector_returns_empty(db):
    store = VectorStore(db)
    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(0))])
    assert (
        store.search(
            ["x"], workspace_ids=None, kinds=None, only_ready=False, limit=10
        )
        == []
    )


def test_search_returns_empty_when_table_is_missing(db):
    store = VectorStore(db)
    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(0))])
    with db.connect() as conn:
        conn.execute("drop table asset_vectors")
    assert (
        store.search(
            _vector(0), workspace_ids=None, kinds=None, only_ready=False, limit=10
        )
        == []
    )


def test_upsert_deduplicates_repeated_asset_rows(db):
    store = VectorStore(db)
    store.upsert(
        [
            VectorRow("a", "w1", "image", "ready", _vector(0)),
            VectorRow("a", "w1", "image", "ready", _vector(1)),
        ]
    )
    assert store.get_vector("a") == _vector(1)
    assert store.all_vectors() == {"a": _vector(1)}
