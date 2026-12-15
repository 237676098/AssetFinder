from fastapi import APIRouter, HTTPException, Request, Response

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
                "error": status.error,
            }
        ]
    }


@router.post("/api/models/{model_id}/download", status_code=202)
def download_model(model_id: str, request: Request, response: Response) -> dict:
    manager = _manager(request)
    if model_id != manager.manifest.id:
        raise _unknown(model_id)
    task = manager.prepare(trigger="manual", force_download=True)
    if task is None:
        response.status_code = 200
        return {"started": False, "reason": "already_ready"}
    return {"started": True, "task_id": task.id}