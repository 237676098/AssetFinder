from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

router = APIRouter()


class AnnotateBody(BaseModel):
    workspace_id: str | None = None
    limit: int = Field(default=2000, ge=1, le=20000)


def _manager(request: Request):
    return request.app.state.vlm_manager


def _runner(request: Request):
    return request.app.state.vlm_runner


def _serialize(request: Request) -> dict:
    manager = _manager(request)
    runner = _runner(request)
    manifest = manager.manifest
    status = manager.status()
    progress = runner.status()
    return {
        "id": manifest.id,
        "name": manifest.name,
        "version": manifest.version,
        "size": sum(item.size for item in manifest.files),
        "state": status.state,
        "downloaded": status.downloaded,
        "total": status.total,
        "speed": status.speed,
        "error": status.error,
        "runtime": status.runtime,
        "port": status.port,
        "annotating": progress.running,
        "paused": progress.paused,
        "done": progress.done,
        "annotate_total": progress.total,
        "annotate_error": progress.error,
    }


@router.get("/api/vlm/status")
def vlm_status(request: Request) -> dict:
    return _serialize(request)


@router.post("/api/vlm/download", status_code=202)
def vlm_download(request: Request) -> dict:
    _manager(request).start_download()
    return {"started": True}


@router.post("/api/vlm/download/pause")
def vlm_download_pause(request: Request) -> dict:
    _manager(request).pause()
    return {"paused": True}


@router.post("/api/vlm/download/retry", status_code=202)
def vlm_download_retry(request: Request) -> dict:
    _manager(request).retry()
    return {"retried": True}


@router.post("/api/vlm/annotate", status_code=202)
def vlm_annotate(body: AnnotateBody, request: Request) -> dict:
    manager = _manager(request)
    if manager.status().state != "ready":
        raise HTTPException(
            status_code=409,
            detail={"code": "vlm_not_ready", "message": "VLM 模型尚未下载完成"},
        )
    _runner(request).start(body.workspace_id, body.limit)
    return {"started": True}


@router.post("/api/vlm/pause")
def vlm_pause(request: Request) -> dict:
    _runner(request).pause()
    return {"paused": True}


@router.post("/api/vlm/resume")
def vlm_resume(request: Request) -> dict:
    _runner(request).resume()
    return {"resumed": True}


@router.post("/api/vlm/stop")
def vlm_stop(request: Request) -> dict:
    _runner(request).stop()
    return {"stopped": True}


@router.post("/api/vlm/runtime/stop")
def vlm_runtime_stop(request: Request) -> dict:
    _manager(request).stop_runtime()
    return {"stopped": True}