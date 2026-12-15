import time

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from ..core.cleanup import delete_workspace_data
from ..core.db import Database
from ..core.workspaces import (
    Workspace,
    WorkspaceError,
    WorkspaceNotFound,
    add_workspace,
    get_workspace,
    list_workspaces,
    update_workspace,
)

router = APIRouter()


class AddWorkspaceBody(BaseModel):
    path: str
    name: str | None = None


class UpdateWorkspaceBody(BaseModel):
    enabled: bool | None = None
    exclude_globs: list[str] | None = None


def _database(request: Request) -> Database:
    return Database(request.app.state.settings.db_path)


def _serialize(workspace: Workspace) -> dict:
    return {
        "id": workspace.id,
        "path": workspace.path,
        "name": workspace.name,
        "enabled": workspace.enabled,
        "exclude_globs": workspace.exclude_globs,
        "created_at": workspace.created_at,
        "last_scan_at": workspace.last_scan_at,
    }


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=400,
        detail={"code": "workspace_error", "message": str(exc)},
    )


def _refresh_watcher(request: Request) -> None:
    watcher = getattr(request.app.state, "watcher", None)
    if watcher is not None:
        watcher.update(
            [workspace for workspace in list_workspaces(_database(request)) if workspace.enabled]
        )


def _request_scan(request: Request, workspace: Workspace, trigger: str) -> None:
    """素材库变化后立即建索引，否则新增目录要等重启或文件变动才可见。"""
    if workspace.enabled:
        request.app.state.index_service.request_scan(workspace.id, trigger)


def _not_found(workspace_id: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "workspace_not_found", "message": f"素材库不存在：{workspace_id}"},
    )


@router.get("/api/workspaces")
def get_workspaces(request: Request) -> list[dict]:
    return [_serialize(workspace) for workspace in list_workspaces(_database(request))]


@router.post("/api/workspaces")
def create_workspace(body: AddWorkspaceBody, request: Request) -> dict:
    try:
        workspace = add_workspace(_database(request), body.path, body.name)
    except WorkspaceError as exc:
        raise _bad_request(exc) from exc
    _refresh_watcher(request)
    _request_scan(request, workspace, "workspace_added")
    return _serialize(workspace)


@router.patch("/api/workspaces/{workspace_id}")
def patch_workspace(workspace_id: str, body: UpdateWorkspaceBody, request: Request) -> dict:
    if body.enabled is None and body.exclude_globs is None:
        raise HTTPException(
            status_code=400,
            detail={"code": "empty_update", "message": "没有可更新的字段"},
        )
    try:
        workspace = update_workspace(
            _database(request),
            workspace_id,
            enabled=body.enabled,
            exclude_globs=body.exclude_globs,
        )
    except WorkspaceNotFound as exc:
        raise _not_found(workspace_id) from exc
    except WorkspaceError as exc:
        raise _bad_request(exc) from exc
    _refresh_watcher(request)
    trigger = "workspace_enabled" if body.enabled is not None else "manual"
    _request_scan(request, workspace, trigger)
    return _serialize(workspace)


@router.delete("/api/workspaces/{workspace_id}")
def remove_workspace(workspace_id: str, request: Request) -> dict:
    # 先停掉该素材库的扫描，避免删除后任务继续写库触发外键错误。
    canceled = request.app.state.index_service.cancel_subject(workspace_id)
    deadline = time.monotonic() + 5.0
    for task_id in canceled:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        request.app.state.tasks.wait_until_terminal(task_id, remaining)
    try:
        delete_workspace_data(
            _database(request),
            workspace_id,
            request.app.state.settings,
            getattr(request.app.state, "vectors", None),
            getattr(request.app.state, "caption_vectors", None),
        )
    except WorkspaceNotFound as exc:
        raise _not_found(workspace_id) from exc
    _refresh_watcher(request)
    return {"deleted": workspace_id}


@router.post("/api/workspaces/{workspace_id}/scan", status_code=202)
def scan_workspace(workspace_id: str, request: Request) -> dict:
    try:
        get_workspace(_database(request), workspace_id)
    except WorkspaceNotFound as exc:
        raise _not_found(workspace_id) from exc
    task = request.app.state.index_service.request_scan(workspace_id, "manual")
    return {"started": True, "task_id": task.id}


@router.get("/api/workspaces/{workspace_id}/stats")
def workspace_stats(workspace_id: str, request: Request) -> dict:
    try:
        get_workspace(_database(request), workspace_id)
    except WorkspaceNotFound as exc:
        raise _not_found(workspace_id) from exc
    with _database(request).connect() as conn:
        row = conn.execute(
            "select count(*) as total,"
            " coalesce(sum(case when status != 'ready' then 1 else 0 end), 0) as incomplete"
            " from assets where workspace_id = ?",
            (workspace_id,),
        ).fetchone()
    return {"asset_count": row["total"], "incomplete_count": row["incomplete"]}