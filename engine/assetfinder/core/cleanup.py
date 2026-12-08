from pathlib import Path

from ..config import Settings
from .assets_store import list_assets_of_workspace
from .db import Database
from .workspaces import delete_workspace


def _unlink_inside(root: Path, key: str | None) -> None:
    if not key:
        return
    root = root.resolve()
    path = (root / Path(key).name).resolve()
    if path.is_relative_to(root):
        path.unlink(missing_ok=True)


def delete_workspace_data(
    db: Database,
    workspace_id: str,
    settings: Settings,
    vectors,
    caption_vectors=None,
) -> None:
    records = list_assets_of_workspace(db, workspace_id)
    asset_ids = [record.id for record in records]
    if vectors is not None:
        vectors.delete(asset_ids)
    if caption_vectors is not None:
        caption_vectors.delete(asset_ids)
    for record in records:
        _unlink_inside(settings.thumbnails_dir, record.thumbnail_key)
        _unlink_inside(settings.previews_dir, record.preview_key)
    delete_workspace(db, workspace_id)