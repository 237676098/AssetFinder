from fastapi import APIRouter, HTTPException, Request

from ..core.tasks import TaskActionUnavailable, TaskCenter, TaskNotFound

router = APIRouter()


def _tasks(request: Request) -> TaskCenter:
    return request.app.state.tasks


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "task_not_found", "message": "任务不存在"},
    )


def _unavailable(exc: TaskActionUnavailable) -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={"code": "task_action_unavailable", "message": str(exc)},
    )


@router.get("/api/activity")
def get_activity(request: Request) -> dict:
    return _tasks(request).snapshot()


def _control(request: Request, task_id: str, action: str) -> dict:
    tasks = _tasks(request)
    try:
        if action == "pause":
            tasks.pause(task_id)
        elif action == "resume":
            tasks.resume(task_id)
        else:
            tasks.cancel(task_id)
    except TaskNotFound as exc:
        raise _not_found() from exc
    except TaskActionUnavailable as exc:
        raise _unavailable(exc) from exc
    return {"ok": True}


@router.post("/api/activity/{task_id}/pause")
def pause_task(task_id: str, request: Request) -> dict:
    return _control(request, task_id, "pause")


@router.post("/api/activity/{task_id}/resume")
def resume_task(task_id: str, request: Request) -> dict:
    return _control(request, task_id, "resume")


@router.post("/api/activity/{task_id}/cancel")
def cancel_task(task_id: str, request: Request) -> dict:
    return _control(request, task_id, "cancel")