from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .api import session, workspaces
from .api.deps import get_token, is_authorized
from .config import Settings


def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="AssetFinder Engine", version=settings.version)
    app.state.settings = settings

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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    return app