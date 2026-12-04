from fastapi import APIRouter, HTTPException, Request

from ..core.workspaces import WorkspaceNotFound, get_workspace

router = APIRouter()


def _workspace_or_404(request: Request, workspace_id: str) -> None:
    try:
        get_workspace(request.app.state.database, workspace_id)
    except WorkspaceNotFound as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "workspace_not_found", "message": f"素材库不存在：{workspace_id}"},
        ) from exc


@router.post("/api/workspaces/{workspace_id}/scan", status_code=202)
def scan_workspace(workspace_id: str, request: Request) -> dict:
    _workspace_or_404(request, workspace_id)
    started = request.app.state.runner.request_scan(workspace_id)
    return {"started": started}


@router.get("/api/index/status")
def index_status(request: Request) -> dict:
    status = request.app.state.runner.status()
    return {
        "running": status.running,
        "paused": status.paused,
        "workspace_id": status.workspace_id,
        "done": status.done,
        "total": status.total,
    }


@router.post("/api/index/pause")
def pause_index(request: Request) -> dict:
    request.app.state.runner.pause()
    return {"paused": True}


@router.post("/api/index/resume")
def resume_index(request: Request) -> dict:
    request.app.state.runner.resume()
    return {"paused": False}