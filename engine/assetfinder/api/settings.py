from fastapi import APIRouter, Request
from pydantic import BaseModel

from ..core.settings_store import read_settings, set_bool
from ..core.workspaces import list_workspaces

router = APIRouter()


class UpdateSettingsBody(BaseModel):
    watch_enabled: bool | None = None
    auto_scan_on_start: bool | None = None


def _apply_watcher(request: Request, watch_enabled: bool) -> None:
    watcher = getattr(request.app.state, "watcher", None)
    if watcher is None:
        return
    if watch_enabled:
        watcher.start([workspace for workspace in list_workspaces(request.app.state.database) if workspace.enabled])
    else:
        watcher.stop()


@router.get("/api/settings")
def get_settings(request: Request) -> dict:
    return read_settings(request.app.state.database)


@router.patch("/api/settings")
def patch_settings(body: UpdateSettingsBody, request: Request) -> dict:
    database = request.app.state.database
    if body.watch_enabled is not None:
        set_bool(database, "watch_enabled", body.watch_enabled)
        _apply_watcher(request, body.watch_enabled)
    if body.auto_scan_on_start is not None:
        set_bool(database, "auto_scan_on_start", body.auto_scan_on_start)
    return read_settings(database)