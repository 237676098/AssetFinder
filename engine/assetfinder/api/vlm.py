from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

router = APIRouter()


class AnnotateBody(BaseModel):
    workspace_id: str | None = None
    limit: int = Field(default=2000, ge=1, le=20000)


def _manager(request: Request):
    return request.app.state.vlm_manager


def _service(request: Request):
    return request.app.state.vlm_service


def _serialize(request: Request) -> dict:
    manager = _manager(request)
    manifest = manager.manifest
    status = manager.status()
    return {
        "id": manifest.id,
        "name": manifest.name,
        "version": manifest.version,
        "size": sum(item.size for item in manifest.files),
        "state": status.state,
        "error": status.error,
        "runtime": status.runtime,
        "port": status.port,
    }


@router.get("/api/vlm/status")
def vlm_status(request: Request) -> dict:
    return _serialize(request)


@router.post("/api/vlm/download", status_code=202)
def vlm_download(request: Request, response: Response) -> dict:
    task = _manager(request).prepare(trigger="manual", force_download=True)
    if task is None:
        response.status_code = 200
        return {"started": False, "reason": "already_ready"}
    return {"started": True, "task_id": task.id}


@router.post("/api/vlm/annotate", status_code=202)
def vlm_annotate(body: AnnotateBody, request: Request, response: Response) -> dict:
    manager = _manager(request)
    if manager.status().state != "ready":
        raise HTTPException(
            status_code=409,
            detail={"code": "vlm_not_ready", "message": "VLM 模型尚未下载完成"},
        )
    started, task_id = _service(request).start(body.workspace_id, body.limit)
    if not started:
        response.status_code = 200
        return {"started": False, "reason": "no_candidates"}
    return {"started": True, "task_id": task_id}


@router.post("/api/vlm/runtime/stop")
def vlm_runtime_stop(request: Request) -> dict:
    _manager(request).stop_runtime()
    return {"stopped": True}