import time

from assetfinder.app import create_app
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from assetfinder.models.downloader import IntegrityError
from assetfinder.models.manager import ModelManager
from assetfinder.models.manifest import ModelFile, ModelManifest
from assetfinder.search.embedder import EMBEDDING_VERSION
from fastapi.testclient import TestClient
from support import scan_workspace_sync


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


def _task(center, task_id):
    snap = center.snapshot()
    return next(t for t in snap["recent"] + snap["active"] if t["id"] == task_id)


class FakeDownloader:
    def __init__(self, settings, manifest, fail=None, calls=None):
        self._settings = settings
        self._manifest = manifest
        self._fail = fail
        self._calls = calls

    def download(self, task, on_progress):
        if self._calls is not None:
            self._calls.append(1)
        if self._fail is not None:
            raise self._fail
        path = _model_path(self._settings, self._manifest)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fake")
        on_progress(0, 4)
        return path.parent


def _manager(
    settings,
    task_center,
    embedder,
    *,
    ready=None,
    fail=None,
    factory=None,
):
    manifest = _manifest()
    on_ready = (lambda emb: ready.append(emb)) if ready is not None else (lambda emb: None)
    return ModelManager(
        settings,
        manifest,
        lambda path: embedder,
        task_center,
        on_ready,
        downloader_factory=factory
        or (lambda models_dir, m: FakeDownloader(settings, manifest, fail=fail)),
    )


def test_prepare_downloads_and_loads(settings, task_center, fake_embedder):
    ready = []
    manager = _manager(settings, task_center, fake_embedder, ready=ready)
    ctx = manager.prepare(force_download=True)
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 5)

    task = _task(task_center, ctx.id)
    assert task["state"] == "succeeded"
    assert task["phase"] == "load"
    assert ready == [fake_embedder]
    assert manager.status().state == "ready"


def test_installed_model_only_loads(settings, task_center, fake_embedder):
    manifest = _manifest()
    path = _model_path(settings, manifest)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"fake")

    def factory(models_dir, m):
        raise AssertionError("已安装模型不应重新下载")

    manager = ModelManager(
        settings,
        manifest,
        lambda p: fake_embedder,
        task_center,
        lambda emb: None,
        downloader_factory=factory,
    )
    ctx = manager.start_if_installed()
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 5)
    assert _task(task_center, ctx.id)["state"] == "succeeded"
    assert manager.status().state == "ready"


def test_load_failure_sets_error(settings, task_center):
    class BadEmbedder:
        ready = False

        def load(self):
            raise RuntimeError("load boom")

    manager = _manager(settings, task_center, BadEmbedder())
    ctx = manager.prepare(force_download=True)
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 5)

    assert _task(task_center, ctx.id)["state"] == "failed"
    assert manager.status().state == "error"
    assert "load boom" in (manager.status().error or "")


def test_download_failure_sets_error(settings, task_center, fake_embedder):
    manager = _manager(
        settings,
        task_center,
        fake_embedder,
        fail=IntegrityError("checksum mismatch"),
    )
    ctx = manager.prepare(force_download=True)
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 5)

    assert _task(task_center, ctx.id)["state"] == "failed"
    assert manager.status().state == "error"
    assert "checksum" in (manager.status().error or "")


def test_session_reports_model_error(settings, task_center):
    class BadEmbedder:
        ready = False

        def load(self):
            raise RuntimeError("load boom")

    manager = _manager(settings, task_center, BadEmbedder(), fail=IntegrityError("bad"))
    ctx = manager.prepare(force_download=True)
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 5)

    app = create_app(settings)
    app.state.model_manager = manager
    client = TestClient(app)
    response = client.get(
        "/api/session", headers={"X-AssetFinder-Token": settings.token}
    )
    assert response.status_code == 200
    assert response.json()["model"]["status"] == "error"
    app.state.tasks.shutdown()


def test_new_assets_get_vectors_when_model_ready(
    settings, db, sample_tree, fake_embedder, vector_store
):
    pipeline = IndexPipeline(
        db,
        settings,
        lambda event_type, payload: None,
        vectors=vector_store,
        embedder=fake_embedder,
    )
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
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