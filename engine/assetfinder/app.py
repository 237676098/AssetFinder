from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .api import assets, events, index, models, search, session, workspaces
from .api.deps import get_token, is_authorized
from .config import Settings
from .core.db import Database
from .core.events import EventBus
from .indexing.pipeline import IndexPipeline
from .indexing.runner import IndexRunner
from .models.manager import ModelManager
from .models.manifest import load_manifest
from .search.embedder import ClipEmbedder
from .search.image_query import ImageQueryCache


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="AssetFinder Engine", version=settings.version)
    database = Database(settings.db_path)
    database.initialize()
    bus = EventBus()
    pipeline = IndexPipeline(database, settings, bus.publish)
    manager = ModelManager(
        settings,
        load_manifest(),
        lambda path: ClipEmbedder(path),
        bus.publish,
    )
    manager.attach_pipeline(pipeline)
    app.state.settings = settings
    app.state.database = database
    app.state.bus = bus
    app.state.pipeline = pipeline
    app.state.runner = IndexRunner(pipeline)
    app.state.vectors = None
    app.state.embedder = None
    app.state.image_cache = ImageQueryCache(settings.tmp_dir)
    app.state.model_manager = manager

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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app