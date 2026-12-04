import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .db import Database


class WorkspaceError(ValueError):
    pass


class WorkspaceNotFound(KeyError):
    pass


@dataclass(frozen=True)
class Workspace:
    id: str
    path: str
    name: str
    enabled: bool
    exclude_globs: list[str]
    created_at: float
    last_scan_at: float | None


def _row_to_workspace(row) -> Workspace:
    return Workspace(
        id=row["id"],
        path=row["path"],
        name=row["name"],
        enabled=bool(row["enabled"]),
        exclude_globs=json.loads(row["exclude_globs"]),
        created_at=row["created_at"],
        last_scan_at=row["last_scan_at"],
    )


def _overlaps(a: Path, b: Path) -> bool:
    left = os.path.normcase(str(a))
    right = os.path.normcase(str(b))
    if left == right:
        return True
    return left.startswith(right + os.sep) or right.startswith(left + os.sep)


def add_workspace(db: Database, raw_path: str, name: str | None = None) -> Workspace:
    path = Path(raw_path).expanduser().resolve()
    if not path.exists() or not path.is_dir():
        raise WorkspaceError(f"目录不存在或不是文件夹：{path}")
    for existing in list_workspaces(db):
        if _overlaps(path, Path(existing.path)):
            raise WorkspaceError("目录与已有素材库重叠，请添加互不包含的目录")

    workspace = Workspace(
        id=uuid.uuid4().hex,
        path=str(path),
        name=name or path.name or str(path),
        enabled=True,
        exclude_globs=[],
        created_at=time.time(),
        last_scan_at=None,
    )
    with db.connect() as conn:
        conn.execute(
            "insert into workspaces (id, path, name, enabled, exclude_globs, created_at, last_scan_at)"
            " values (?, ?, ?, ?, ?, ?, ?)",
            (
                workspace.id,
                workspace.path,
                workspace.name,
                1,
                json.dumps(workspace.exclude_globs),
                workspace.created_at,
                workspace.last_scan_at,
            ),
        )
    return workspace


def list_workspaces(db: Database) -> list[Workspace]:
    with db.connect() as conn:
        rows = conn.execute("select * from workspaces order by created_at, id").fetchall()
    return [_row_to_workspace(row) for row in rows]


def get_workspace(db: Database, workspace_id: str) -> Workspace:
    with db.connect() as conn:
        row = conn.execute("select * from workspaces where id = ?", (workspace_id,)).fetchone()
    if row is None:
        raise WorkspaceNotFound(workspace_id)
    return _row_to_workspace(row)


def update_workspace(
    db: Database,
    workspace_id: str,
    *,
    enabled: bool | None = None,
    exclude_globs: list[str] | None = None,
) -> Workspace:
    workspace = get_workspace(db, workspace_id)
    new_enabled = workspace.enabled if enabled is None else enabled
    new_globs = workspace.exclude_globs if exclude_globs is None else exclude_globs
    if not all(isinstance(pattern, str) for pattern in new_globs):
        raise WorkspaceError("排除规则必须是字符串列表")
    with db.connect() as conn:
        conn.execute(
            "update workspaces set enabled = ?, exclude_globs = ? where id = ?",
            (1 if new_enabled else 0, json.dumps(new_globs), workspace_id),
        )
    return get_workspace(db, workspace_id)


def delete_workspace(db: Database, workspace_id: str) -> None:
    get_workspace(db, workspace_id)
    with db.connect() as conn:
        conn.execute("delete from workspaces where id = ?", (workspace_id,))


def touch_workspace_scan(db: Database, workspace_id: str, scanned_at: float) -> None:
    with db.connect() as conn:
        conn.execute(
            "update workspaces set last_scan_at = ? where id = ?",
            (scanned_at, workspace_id),
        )