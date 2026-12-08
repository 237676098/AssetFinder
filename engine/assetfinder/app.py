import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .api import (
    assets,
    events,
    index,
    models,
    search,
    session,
    settings as settings_api,
    vlm as vlm_api,
    workspaces,
)
from .api.deps import get_token, is_authorized
from .config import Settings
from .core.db import Database
from .core.events import EventBus
from .core.settings_store import get_bool
from .core.workspaces import list_workspaces
from .indexing.migrate import migrate_no_name_caption
from .indexing.pipeline import IndexPipeline
from .indexing.runner import IndexRunner
from .core.lancedb_store import VectorStore
from .indexing.watcher import WorkspaceWatcher
from .models.manager import ModelManager
from .models.manifest import load_manifest
from .search.embedder import ClipEmbedder
from .search.image_query import ImageQueryCache
from .vlm.manager import VlmManager
from .vlm.runner import VlmRunner


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.bus.bind_loop(asyncio.get_running_loop())
    app.state.model_manager.start_if_installed()
    runner = app.state.runner
    watcher = WorkspaceWatcher(runner)
    app.state.watcher = watcher
    database = app.state.database
    migrate_no_name_caption(database, app.state.settings)
    workspace_list = list_workspaces(database)
    if get_bool(database, "auto_scan_on_start", True):
        for workspace in workspace_list:
            if workspace.enabled:
                runner.request_scan(workspace.id)
    if get_bool(database, "watch_enabled", True):
        watcher.start(workspace_list)
    try:
        yield
    finally:
        watcher.stop()
        runner.shutdown()
        app.state.vlm_runner.stop()
        app.state.vlm_manager.stop_runtime()


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="AssetFinder Engine", version=settings.version, lifespan=lifespan)
    database = Database(settings.db_path)
    database.initialize()
    bus = EventBus()
    vectors = VectorStore(settings.lance_dir)
    caption_vectors = VectorStore(settings.lance_dir, table_name="captions")
    pipeline = IndexPipeline(
        database,
        settings,
        bus.publish,
        vectors=vectors,
        caption_vectors=caption_vectors,
    )
    manager = ModelManager(
        settings,
        load_manifest(),
        lambda path: ClipEmbedder(path),
        bus.publish,
    )
    manager.attach_pipeline(pipeline)
    vlm_manager = VlmManager(settings, bus.publish)
    vlm_runner = VlmRunner(
        database,
        settings,
        vlm_manager,
        bus.publish,
        caption_vectors=caption_vectors,
        embedder=manager.embedder,
    )
    app.state.settings = settings
    app.state.database = database
    app.state.bus = bus
    app.state.pipeline = pipeline
    app.state.runner = IndexRunner(pipeline)
    app.state.vectors = vectors
    app.state.caption_vectors = caption_vectors
    app.state.embedder = None
    app.state.image_cache = ImageQueryCache(settings.tmp_dir)
    app.state.model_manager = manager
    app.state.vlm_manager = vlm_manager
    app.state.vlm_runner = vlm_runner
    app.state.watcher = None

    @app.middleware("http")
    async def token_guard(request: Request, call_next):
        if request.method == "OPTIONS":
            return Response(status_code=200)
        if request.url.path.startswith("/api/") and not is_authorized(
            settings.token, get_token(request)
        ):
            return JSONResponse(
                {"code": "unauthorized", "message": "缺少或错误的访问令牌"},
                status_code=401,
            )
        return await call_next(request)

    app.include_router(session.router)
    app.include_router(workspaces.router)
    app.include_router(assets.router)
    app.include_router(index.router)
    app.include_router(events.router)
    app.include_router(search.router)
    app.include_router(models.router)
    app.include_router(vlm_api.router)
    app.include_router(settings_api.router)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app