from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse

from ..core.assets_store import AssetNotFound, AssetRecord, get_asset
from ..core.workspaces import get_workspace
from ..indexing.spine import runtime_atlas_text
from ..search.service import SearchFilters, SearchRequest, search_assets
from .search import VALID_KINDS, card_json

router = APIRouter()

MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".apng": "image/apng",
}


def _serialize(asset: AssetRecord) -> dict:
    return {
        "id": asset.id,
        "workspace_id": asset.workspace_id,
        "kind": asset.kind,
        "display_name": asset.display_name,
        "primary_path": asset.primary_path,
        "related_paths": list(asset.related_paths),
        "status": asset.status,
        "caption": asset.caption,
        "meta": asset.meta,
        "width": asset.width,
        "height": asset.height,
        "size_bytes": asset.size_bytes,
        "mtime": asset.mtime,
        "embedding_version": asset.embedding_version,
        "indexed_at": asset.indexed_at,
        "error": asset.error,
        "thumb_url": f"/api/assets/{asset.id}/thumb" if asset.thumbnail_key else None,
        "preview_url": (
            f"/api/assets/{asset.id}/preview"
            if asset.preview_key or asset.kind != "spine"
            else None
        ),
    }


def _not_found(asset_id: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "asset_not_found", "message": f"资产不存在：{asset_id}"},
    )


def _forbidden() -> HTTPException:
    return HTTPException(
        status_code=403,
        detail={"code": "path_outside_workspace", "message": "路径不在素材库范围内"},
    )


def _require_inside(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    if not resolved.is_relative_to(root.resolve()):
        raise _forbidden()
    return resolved


def _asset_or_404(request: Request, asset_id: str) -> AssetRecord:
    try:
        return get_asset(request.app.state.database, asset_id)
    except AssetNotFound as exc:
        raise _not_found(asset_id) from exc


@router.get("/api/assets/{asset_id}")
def get_asset_detail(asset_id: str, request: Request) -> dict:
    return _serialize(_asset_or_404(request, asset_id))


@router.get("/api/assets/{asset_id}/thumb")
def get_asset_thumb(asset_id: str, request: Request) -> FileResponse:
    asset = _asset_or_404(request, asset_id)
    if not asset.thumbnail_key:
        raise _not_found(asset_id)
    root = request.app.state.settings.thumbnails_dir
    path = _require_inside(root / asset.thumbnail_key, root)
    if not path.is_file():
        raise _not_found(asset_id)
    return FileResponse(path, media_type="image/webp")


def _mime_type(path: Path) -> str:
    name = path.name.lower()
    if name.endswith(".atlas") or name.endswith(".atlas.txt"):
        return "text/plain"
    if path.suffix.lower() == ".json":
        return "application/json"
    return MIME_TYPES.get(path.suffix.lower(), "application/octet-stream")


def _atlas_of(asset: AssetRecord) -> Path | None:
    for path in (asset.primary_path, *asset.related_paths):
        name = Path(path).name.lower()
        if name.endswith(".atlas") or name.endswith(".atlas.txt"):
            return Path(path)
    return None


@router.get("/api/assets/{asset_id}/spine/{token}/skeleton")
def spine_skeleton(asset_id: str, token: str, request: Request) -> FileResponse:
    asset = _asset_or_404(request, asset_id)
    path = Path(asset.primary_path)
    if not path.is_file():
        raise _not_found(asset_id)
    return FileResponse(path, media_type=_mime_type(path))


@router.get("/api/assets/{asset_id}/spine/{token}/atlas")
def spine_atlas(asset_id: str, token: str, request: Request) -> PlainTextResponse:
    asset = _asset_or_404(request, asset_id)
    atlas = _atlas_of(asset)
    if atlas is None or not atlas.is_file():
        raise _not_found(asset_id)
    return PlainTextResponse(runtime_atlas_text(atlas.read_text(encoding="utf-8")))


@router.get("/api/assets/{asset_id}/spine/{token}/{file_path:path}")
def spine_file(
    asset_id: str, token: str, file_path: str, request: Request
) -> FileResponse:
    asset = _asset_or_404(request, asset_id)
    base = Path(asset.primary_path).parent.resolve()
    target = (base / file_path).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise _not_found(asset_id)
    return FileResponse(target, media_type=_mime_type(target))


@router.get("/api/assets/{asset_id}/similar")
def get_similar_assets(
    asset_id: str,
    request: Request,
    kind: str = "all",
    workspace_id: str | None = None,
    only_ready: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    _asset_or_404(request, asset_id)
    if kind not in VALID_KINDS:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_kind", "message": f"不支持的素材类型：{kind}"},
        )
    vectors = getattr(request.app.state, "vectors", None)
    if vectors is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "semantic_unavailable", "message": "向量索引未就绪"},
        )
    vector = vectors.get_vector(asset_id)
    if vector is None:
        raise HTTPException(
            status_code=409,
            detail={"code": "no_vector", "message": "该资产尚无向量，无法搜索相似"},
        )
    page = search_assets(
        request.app.state.database,
        vectors,
        getattr(request.app.state, "embedder", None),
        SearchRequest(
            query=None,
            image_vector=vector,
            text_weight=0.0,
            filters=SearchFilters(
                kinds=None if kind == "all" else frozenset({kind}),
                workspace_id=workspace_id,
                only_ready=only_ready,
            ),
            limit=min(max(limit, 1), 200),
            offset=max(offset, 0),
        ),
    )
    return {
        "items": [card_json(card) for card in page.items],
        "total": page.total,
        "offset": page.offset,
        "limit": page.limit,
        "semantic": page.semantic,
    }


@router.get("/api/assets/{asset_id}/preview")
def get_asset_preview(asset_id: str, request: Request) -> FileResponse:
    asset = _asset_or_404(request, asset_id)
    settings = request.app.state.settings
    database = request.app.state.database

    if asset.kind == "spine":
        if not asset.preview_key:
            raise _not_found(asset_id)
        root = settings.previews_dir
        path = _require_inside(root / asset.preview_key, root)
        media_type = "image/png"
    else:
        workspace = get_workspace(database, asset.workspace_id)
        path = _require_inside(Path(asset.primary_path), Path(workspace.path))
        media_type = MIME_TYPES.get(Path(asset.primary_path).suffix.lower(), "application/octet-stream")
        if asset.kind == "apng":
            media_type = "image/apng"

    if not path.is_file():
        raise _not_found(asset_id)
    return FileResponse(path, media_type=media_type)