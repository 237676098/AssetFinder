from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/api/session")
def get_session(request: Request) -> dict:
    settings = request.app.state.settings
    manager = getattr(request.app.state, "model_manager", None)
    if manager is None:
        model = {"status": "missing"}
        semantic_ready = False
    else:
        status = manager.status()
        model = {
            "status": status.state,
            "downloaded": status.downloaded,
            "total": status.total,
            "speed": status.speed,
            "error": status.error,
        }
        semantic_ready = manager.embedder() is not None
    return {
        "version": settings.version,
        "model": model,
        "semantic_ready": semantic_ready,
    }