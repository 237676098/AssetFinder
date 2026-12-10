import io

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

from ..core.assets_store import AssetCard
from ..search.image_query import MAX_UPLOAD_BYTES
from ..search.service import SearchFilters, SearchRequest, search_assets

router = APIRouter()

VALID_KINDS = {"all", "image", "apng", "spine"}


class SearchFiltersBody(BaseModel):
    kind: str = "all"
    kinds: list[str] | None = None
    workspace_id: str | None = None
    only_ready: bool = False
    min_size: int | None = None
    max_size: int | None = None


class SearchBody(BaseModel):
    query: str | None = None
    image_query_id: str | None = None
    weights: str = "image"
    filters: SearchFiltersBody = Field(default_factory=SearchFiltersBody)
    limit: int = 100
    offset: int = 0


def _bad(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={"code": code, "message": message})


def _normalize_kinds(filters: SearchFiltersBody) -> frozenset[str] | None:
    if filters.kinds is not None:
        invalid = [
            kind for kind in filters.kinds if kind not in VALID_KINDS or kind == "all"
        ]
        if invalid:
            raise _bad("invalid_kind", f"不支持的素材类型：{invalid[0]}")
        return frozenset(filters.kinds) if filters.kinds else None
    if filters.kind == "all":
        return None
    if filters.kind not in VALID_KINDS:
        raise _bad("invalid_kind", f"不支持的素材类型：{filters.kind}")
    return frozenset({filters.kind})


def _validate_size_range(filters: SearchFiltersBody) -> None:
    if filters.min_size is not None and filters.min_size < 0:
        raise _bad("invalid_size_range", "min_size 不能为负数")
    if filters.max_size is not None and filters.max_size < 0:
        raise _bad("invalid_size_range", "max_size 不能为负数")
    if (
        filters.min_size is not None
        and filters.max_size is not None
        and filters.min_size > filters.max_size
    ):
        raise _bad("invalid_size_range", "min_size 不能大于 max_size")


def _embedder(request: Request):
    embedder = getattr(request.app.state, "embedder", None)
    if embedder is None:
        manager = getattr(request.app.state, "model_manager", None)
        if manager is not None:
            embedder = manager.embedder()
    return embedder


def card_json(card: AssetCard) -> dict:
    return {
        "id": card.id,
        "workspace_id": card.workspace_id,
        "kind": card.kind,
        "display_name": card.display_name,
        "primary_path": card.primary_path,
        "status": card.status,
        "width": card.width,
        "height": card.height,
        "meta": card.meta,
        "caption": card.caption,
        "score": card.score,
        "thumb_url": f"/api/assets/{card.id}/thumb" if card.thumbnail_key else None,
    }


def _search_page(db, vectors, embedder, request: SearchRequest, caption_vectors=None, caption_mode="off") -> dict:
    page = search_assets(db, vectors, embedder, request, caption_vectors, caption_mode)
    return {
        "items": [card_json(card) for card in page.items],
        "total": page.total,
        "offset": page.offset,
        "limit": page.limit,
        "semantic": page.semantic,
    }


@router.post("/api/search")
def search(body: SearchBody, request: Request) -> dict:
    kinds = _normalize_kinds(body.filters)
    _validate_size_range(body.filters)
    if body.weights not in {"image", "balanced"}:
        raise _bad("invalid_weights", f"不支持的匹配权重：{body.weights}")

    limit = min(max(body.limit, 1), 200)
    offset = max(body.offset, 0)
    embedder = _embedder(request)

    image_vector = None
    text_weight = 0.0
    if body.image_query_id:
        cache = request.app.state.image_cache
        image = cache.get(body.image_query_id)
        if image is None:
            raise _bad("image_query_unknown", "参考图不存在或已过期，请重新选择")
        image_vector = cache.get_vector(body.image_query_id)
        if image_vector is None:
            if embedder is None or not getattr(embedder, "ready", False):
                raise _bad("semantic_unavailable", "语义模型未就绪，无法处理参考图")
            image_vector = embedder.encode_image(image)
        text_weight = 0.5 if body.weights == "balanced" else 0.35

    return _search_page(
        request.app.state.database,
        getattr(request.app.state, "vectors", None),
        embedder,
        SearchRequest(
            query=(body.query or "").strip() or None,
            image_vector=image_vector,
            text_weight=text_weight,
            filters=SearchFilters(
                kinds=kinds,
                workspace_id=body.filters.workspace_id,
                only_ready=body.filters.only_ready,
                min_size=body.filters.min_size,
                max_size=body.filters.max_size,
            ),
            limit=limit,
            offset=offset,
            use_expansions=False,
            use_keyword_ngrams=False,
        ),
        getattr(request.app.state, "caption_vectors", None),
        "off",
    )


@router.post("/api/search/image")
async def upload_image(request: Request, file: UploadFile = File(...)) -> dict:
    embedder = _embedder(request)
    if embedder is None or not getattr(embedder, "ready", False):
        raise HTTPException(
            status_code=409,
            detail={"code": "semantic_unavailable", "message": "语义模型未就绪"},
        )

    data = bytearray()
    while chunk := await file.read(64 * 1024):
        data.extend(chunk)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail={"code": "image_too_large", "message": "参考图不能超过 20MB"},
            )
    if not data:
        raise _bad("empty_image", "参考图为空")

    try:
        with Image.open(io.BytesIO(bytes(data))) as source:
            source.load()
            image = source.convert("RGB")
    except Exception as exc:
        raise _bad("invalid_image", "无法读取参考图") from exc

    try:
        vector = embedder.encode_image(image)
    except Exception as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "semantic_unavailable", "message": f"参考图编码失败：{exc}"},
        ) from exc

    try:
        query_id = request.app.state.image_cache.put(image, vector)
    except ValueError as exc:
        raise HTTPException(
            status_code=413,
            detail={"code": "image_too_large", "message": str(exc)},
        ) from exc
    return {
        "image_query_id": query_id,
        "thumb_url": f"/api/search/image/{query_id}/thumb",
    }


@router.get("/api/search/image/{query_id}/thumb")
def image_query_thumb(query_id: str, request: Request) -> FileResponse:
    path = request.app.state.image_cache.thumb_path(query_id)
    if path is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "image_query_unknown", "message": "参考图不存在或已过期"},
        )
    return FileResponse(path, media_type="image/webp")