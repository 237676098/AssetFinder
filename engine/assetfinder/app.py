import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .api import (
    activity,
    assets,
    events,
    models,
    search,
    session,
    workspaces,
)
from .api import settings as settings_api
from .api import vlm as vlm_api
from .api.deps import get_token, is_authorized
from .config import Settings
from .core.db import Database
from .core.events import EventBus
from .core.settings_store import get_bool
from .core.tasks import TaskCenter
from .core.vector_store import VectorStore, migrate_vector_store
from .core.workspaces import list_workspaces
from .indexing.backfill import EmbeddingBackfill
from .indexing.migrate import migrate_no_name_caption
from .indexing.pipeline import IndexPipeline
from .indexing.service import IndexService
from .indexing.watcher import WorkspaceWatcher
from .models.manager import ModelManager
from .models.manifest import load_manifest
from .search.embedder import ClipEmbedder
from .search.image_query import ImageQueryCache
from .vlm.manager import VlmManager
from .vlm.runner import VlmAnnotateService


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.bus.bind_loop(asyncio.get_running_loop())
    database = app.state.database
    migrate_vector_store(database, app.state.settings.data_dir)
    app.state.model_manager.start_if_installed()
    index_service = app.state.index_service
    watcher = WorkspaceWatcher(index_service)
    app.state.watcher = watcher
    migrate_no_name_caption(database, app.state.caption_vectors)
    workspace_list = list_workspaces(database)
    if get_bool(database, "auto_scan_on_start", True):
        for workspace in workspace_list:
            if workspace.enabled:
                index_service.request_scan(workspace.id, "startup")
    if get_bool(database, "watch_enabled", True):
        watcher.start(workspace_list)
    try:
        yield
    finally:
        watcher.stop()
        app.state.tasks.shutdown()
        app.state.vlm_manager.stop_runtime()


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="AssetFinder Engine", version=settings.version, lifespan=lifespan)
    database = Database(settings.db_path)
    database.initialize()
    bus = EventBus()
    tasks = TaskCenter(bus.publish)
    vectors = VectorStore(database)
    caption_vectors = VectorStore(database, "caption_vectors")
    pipeline = IndexPipeline(
        database,
        settings,
        bus.publish,
        vectors=vectors,
        caption_vectors=caption_vectors,
    )
    backfill = EmbeddingBackfill(database, pipeline, tasks)

    def on_model_ready(embedder) -> None:
        pipeline.set_embedder(embedder)
        backfill.request()

    manager = ModelManager(
        settings,
        load_manifest(),
        lambda path: ClipEmbedder(path),
        tasks,
        on_model_ready,
    )
    vlm_manager = VlmManager(settings, tasks)
    vlm_service = VlmAnnotateService(
        database,
        settings,
        vlm_manager,
        tasks,
        caption_vectors=caption_vectors,
        embedder=manager.embedder,
    )
    app.state.settings = settings
    app.state.database = database
    app.state.bus = bus
    app.state.tasks = tasks
    app.state.pipeline = pipeline
    app.state.index_service = IndexService(database, pipeline, tasks)
    app.state.backfill = backfill
    app.state.vectors = vectors
    app.state.caption_vectors = caption_vectors
    app.state.embedder = None
    app.state.image_cache = ImageQueryCache(settings.tmp_dir)
    app.state.model_manager = manager
    app.state.vlm_manager = vlm_manager
    app.state.vlm_service = vlm_service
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
    app.include_router(activity.router)
    app.include_router(workspaces.router)
    app.include_router(assets.router)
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