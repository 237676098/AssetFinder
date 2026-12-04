from fastapi import APIRouter, HTTPException, Request

router = APIRouter()


def _manager(request: Request):
    return request.app.state.model_manager


def _unknown(model_id: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "model_not_found", "message": f"未知模型：{model_id}"},
    )


@router.get("/api/models")
def list_models(request: Request) -> dict:
    manager = _manager(request)
    manifest = manager.manifest
    status = manager.status()
    return {
        "models": [
            {
                "id": manifest.id,
                "name": manifest.name,
                "version": manifest.version,
                "size": sum(model_file.size for model_file in manifest.files),
                "state": status.state,
                "downloaded": status.downloaded,
                "total": status.total,
                "speed": status.speed,
                "error": status.error,
            }
        ]
    }


@router.post("/api/models/{model_id}/download", status_code=202)
def download_model(model_id: str, request: Request) -> dict:
    manager = _manager(request)
    if model_id != manager.manifest.id:
        raise _unknown(model_id)
    manager.start_download()
    return {"started": True}


@router.post("/api/models/{model_id}/pause")
def pause_model(model_id: str, request: Request) -> dict:
    manager = _manager(request)
    if model_id != manager.manifest.id:
        raise _unknown(model_id)
    manager.pause()
    return {"paused": True}


@router.post("/api/models/{model_id}/retry")
def retry_model(model_id: str, request: Request) -> dict:
    manager = _manager(request)
    if model_id != manager.manifest.id:
        raise _unknown(model_id)
    manager.retry()
    return {"retried": True}