from assetfinder.core.assets_store import (
    clear_embedding_versions,
    count_assets_without_embeddings,
    list_assets_of_workspace,
)
from assetfinder.core.vector_store import VectorRow, VectorStore
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.backfill import EmbeddingBackfill
from assetfinder.indexing.pipeline import IndexPipeline
from support import scan_workspace_sync


def _task(center, task_id):
    snap = center.snapshot()
    return next(t for t in snap["recent"] + snap["active"] if t["id"] == task_id)


def _seed(settings, db, sample_tree, vector_store):
    pipeline = IndexPipeline(
        db, settings, lambda event_type, payload: None, vectors=vector_store
    )
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    return pipeline, ws


def test_backfill_processes_all_missing_assets(
    settings, db, sample_tree, task_center, fake_embedder, vector_store
):
    pipeline, _ = _seed(settings, db, sample_tree, vector_store)
    assert count_assets_without_embeddings(db) == 4
    pipeline.set_embedder(fake_embedder)

    ctx = EmbeddingBackfill(db, pipeline, task_center).request()
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 10)

    task = _task(task_center, ctx.id)
    assert task["state"] == "succeeded"
    assert task["total"] == 4
    assert task["done"] == 4
    assert task["failed"] == 0
    assert count_assets_without_embeddings(db) == 0
    assert vector_store.search(
        [1.0] + [0.0] * 511,
        workspace_ids=None,
        kinds=None,
        only_ready=False,
        limit=10,
    )


def test_backfill_skips_failed_items_without_looping(
    settings, db, sample_tree, task_center, fake_embedder, vector_store, monkeypatch
):
    pipeline, _ = _seed(settings, db, sample_tree, vector_store)
    pipeline.set_embedder(fake_embedder)
    attempted = []

    def embed_assets(records, *, invalidate_captions=True):
        attempted.extend(record.id for record in records)
        return len(records) - 1

    monkeypatch.setattr(pipeline, "embed_assets", embed_assets)

    ctx = EmbeddingBackfill(db, pipeline, task_center).request()
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 10)

    task = _task(task_center, ctx.id)
    assert task["state"] == "succeeded"
    assert task["done"] == 4
    assert task["failed"] == 1
    assert len(attempted) == 4


def test_backfill_embeds_each_batch_once(
    settings, db, sample_tree, task_center, fake_embedder, vector_store, monkeypatch
):
    pipeline, _ = _seed(settings, db, sample_tree, vector_store)
    pipeline.set_embedder(fake_embedder)
    calls = []

    def embed_assets(records, *, invalidate_captions=True):
        calls.append(len(records))
        return len(records)

    monkeypatch.setattr(pipeline, "embed_assets", embed_assets)
    ctx = EmbeddingBackfill(db, pipeline, task_center).request()
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 10)
    assert calls == [4]


def test_backfill_rewrites_vector_when_mark_is_null(
    settings, db, sample_tree, task_center, fake_embedder, vector_store
):
    pipeline, ws = _seed(settings, db, sample_tree, vector_store)
    pipeline.set_embedder(fake_embedder)
    with db.connect() as conn:
        conn.execute("update assets set embedding_version = 'x'")
    asset = next(a for a in list_assets_of_workspace(db, ws.id) if a.kind == "image")
    stale = [0.0] * 512
    stale[7] = 1.0
    vector_store.upsert([VectorRow(asset.id, ws.id, asset.kind, asset.status, stale)])
    with db.connect() as conn:
        conn.execute(
            "update assets set embedding_version = null where id = ?", (asset.id,)
        )

    ctx = EmbeddingBackfill(db, pipeline, task_center).request()
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 10)

    assert vector_store.get_vector(asset.id) == fake_embedder.default
    with db.connect() as conn:
        mark = conn.execute(
            "select embedding_version from assets where id = ?", (asset.id,)
        ).fetchone()[0]
    assert mark is not None


def test_backfill_preserves_caption_vectors(
    settings, db, sample_tree, task_center, fake_embedder, vector_store
):
    caption_vectors = VectorStore(db, "caption_vectors")
    pipeline = IndexPipeline(
        db,
        settings,
        lambda *_: None,
        vectors=vector_store,
        caption_vectors=caption_vectors,
    )
    pipeline.set_embedder(fake_embedder)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    asset = next(a for a in list_assets_of_workspace(db, ws.id) if a.kind == "image")
    caption = [0.0] * 512
    caption[5] = 1.0
    caption_vectors.upsert(
        [VectorRow(asset.id, ws.id, asset.kind, asset.status, caption)]
    )
    with db.connect() as conn:
        conn.execute(
            "update assets set embedding_version = null where id = ?", (asset.id,)
        )

    ctx = EmbeddingBackfill(db, pipeline, task_center).request()
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 10)

    assert vector_store.get_vector(asset.id) == fake_embedder.default
    assert caption_vectors.get_vector(asset.id) == caption


def test_backfill_returns_none_when_nothing_missing(
    settings, db, sample_tree, task_center, fake_embedder, vector_store
):
    pipeline, _ = _seed(settings, db, sample_tree, vector_store)
    pipeline.set_embedder(fake_embedder)
    with db.connect() as conn:
        conn.execute("update assets set embedding_version = 'x'")
    assert EmbeddingBackfill(db, pipeline, task_center).request() is None


def test_clear_embedding_versions_resets_every_asset(settings, db, sample_tree, vector_store):
    _seed(settings, db, sample_tree, vector_store)
    with db.connect() as conn:
        conn.execute("update assets set embedding_version = 'x'")

    assert clear_embedding_versions(db) == 4
    assert count_assets_without_embeddings(db) == 4