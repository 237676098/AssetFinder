from fastapi import APIRouter, Request

router = APIRouter()


@router.get("/api/session")
def get_session(request: Request) -> dict:
    settings = request.app.state.settings
    return {
        "version": settings.version,
        "model": {"status": "missing"},
    }