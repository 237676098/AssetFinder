from assetfinder.core.lancedb_store import VectorRow, VectorStore


def _vector(axis: int) -> list[float]:
    values = [0.0] * 512
    values[axis] = 1.0
    return values


def test_upsert_search_and_filters(tmp_path):
    store = VectorStore(tmp_path / "lance")
    store.upsert(
        [
            VectorRow("a", "w1", "image", "ready", _vector(0)),
            VectorRow("b", "w1", "spine", "incomplete", _vector(1)),
        ]
    )
    hits = store.search(_vector(0), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10)
    assert hits[0].asset_id == "a" and hits[0].score > hits[1].score
    assert [
        hit.asset_id
        for hit in store.search(
            _vector(0), workspace_ids={"w1"}, kinds={"spine"}, only_ready=False, limit=10
        )
    ] == ["b"]
    assert [
        hit.asset_id
        for hit in store.search(
            _vector(0), workspace_ids={"w1"}, kinds=None, only_ready=True, limit=10
        )
    ] == ["a"]


def test_upsert_replaces_delete_and_get(tmp_path):
    store = VectorStore(tmp_path / "lance")
    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(0))])
    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(2))])
    assert store.get_vector("a") == _vector(2)
    store.delete(["a"])
    assert store.search(_vector(2), workspace_ids=None, kinds=None, only_ready=False, limit=10) == []


def test_empty_workspace_set_returns_no_hits(tmp_path):
    store = VectorStore(tmp_path / "lance")
    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(0))])
    assert store.search(_vector(0), workspace_ids=set(), kinds=None, only_ready=False, limit=10) == []