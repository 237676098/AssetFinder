import time

from fastapi.testclient import TestClient

from assetfinder.app import create_app
from assetfinder.core.assets_store import assets_without_embeddings
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from assetfinder.models.downloader import DownloadPaused, IntegrityError
from assetfinder.models.manager import ModelManager
from assetfinder.models.manifest import ModelFile, ModelManifest
from assetfinder.search.embedder import EMBEDDING_VERSION


def _manifest() -> ModelManifest:
    return ModelManifest(
        id="test-model",
        name="Test Model",
        version="1.0.0",
        files=(
            ModelFile(
                name="model.bin",
                size=4,
                sha256="0" * 64,
                urls=("http://example.invalid/model.bin",),
            ),
        ),
    )


def _model_path(settings, manifest):
    return settings.models_dir / manifest.id / manifest.files[0].name


def _wait(predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition not met in time")


def _success_factory(settings, manifest):
    def factory(on_progress):
        class Downloader:
            def download(self, pause_event):
                path = _model_path(settings, manifest)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fake")
                return path.parent

        return Downloader()

    return factory


def test_download_state_machine(settings, fake_embedder):
    manifest = _manifest()
    events = []
    manager = ModelManager(
        settings,
        manifest,
        lambda path: fake_embedder,
        lambda event_type, payload: events.append((event_type, payload)),
        downloader_factory=_success_factory(settings, manifest),
    )
    manager.start_download()
    _wait(lambda: manager.status().state == "ready")
    assert manager.embedder() is fake_embedder
    assert any(
        event_type == "model_state" and payload.get("state") == "ready"
        for event_type, payload in events
    )


def test_pause_and_retry(settings, fake_embedder):
    manifest = _manifest()
    calls = {"count": 0}

    def factory(on_progress):
        calls["count"] += 1
        if calls["count"] == 1:

            class Pausing:
                def download(self, pause_event):
                    pause_event.wait(2)
                    raise DownloadPaused("paused")

            return Pausing()

        class Success:
            def download(self, pause_event):
                path = _model_path(settings, manifest)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fake")
                return path.parent

        return Success()

    manager = ModelManager(
        settings,
        manifest,
        lambda path: fake_embedder,
        lambda event_type, payload: None,
        downloader_factory=factory,
    )
    manager.start_download()
    _wait(lambda: manager.status().state == "downloading")
    manager.pause()
    _wait(lambda: manager.status().state == "paused")
    manager.retry()
    _wait(lambda: manager.status().state == "ready")


def test_sha_mismatch_sets_error_and_session_reports_it(settings, fake_embedder):
    manifest = _manifest()

    def factory(on_progress):
        class Broken:
            def download(self, pause_event):
                raise IntegrityError("checksum mismatch")

        return Broken()

    manager = ModelManager(
        settings,
        manifest,
        lambda path: fake_embedder,
        lambda event_type, payload: None,
        downloader_factory=factory,
    )
    manager.start_download()
    _wait(lambda: manager.status().state == "error")

    app = create_app(settings)
    app.state.model_manager = manager
    client = TestClient(app)
    response = client.get(
        "/api/session",
        headers={"X-AssetFinder-Token": settings.token},
    )
    assert response.status_code == 200
    assert response.json()["model"]["status"] == "error"


def test_ready_triggers_backfill(settings, db, sample_tree, fake_embedder, vector_store):
    pipeline = IndexPipeline(
        db, settings, lambda event_type, payload: None, vectors=vector_store
    )
    ws = add_workspace(db, str(sample_tree))
    pipeline.scan_workspace(ws.id)
    assert len(assets_without_embeddings(db, 100)) == 4

    manifest = _manifest()
    manager = ModelManager(
        settings,
        manifest,
        lambda path: fake_embedder,
        lambda event_type, payload: None,
        downloader_factory=_success_factory(settings, manifest),
    )
    manager.attach_pipeline(pipeline)
    manager.start_download()
    _wait(lambda: manager.status().state == "ready")
    _wait(lambda: len(assets_without_embeddings(db, 100)) == 0)

    hits = vector_store.search(
        [1.0] + [0.0] * 511,
        workspace_ids=None,
        kinds=None,
        only_ready=False,
        limit=10,
    )
    assert hits


def test_new_assets_get_vectors_when_model_ready(settings, db, sample_tree, fake_embedder, vector_store):
    pipeline = IndexPipeline(
        db,
        settings,
        lambda event_type, payload: None,
        vectors=vector_store,
        embedder=fake_embedder,
    )
    ws = add_workspace(db, str(sample_tree))
    pipeline.scan_workspace(ws.id)
    with db.connect() as conn:
        versions = [row[0] for row in conn.execute("select embedding_version from assets")]
    assert versions and all(version == EMBEDDING_VERSION for version in versions)
    assert vector_store.search(
        [1.0] + [0.0] * 511,
        workspace_ids=None,
        kinds=None,
        only_ready=False,
        limit=10,
    )