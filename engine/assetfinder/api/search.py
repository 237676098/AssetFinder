from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ..core.assets_store import AssetCard
from ..search.service import SearchFilters, SearchRequest, search_assets

router = APIRouter()

VALID_KINDS = {"all", "image", "apng", "spine"}


class SearchFiltersBody(BaseModel):
    kind: str = "all"
    workspace_id: str | None = None
    only_ready: bool = False


class SearchBody(BaseModel):
    query: str | None = None
    image_query_id: str | None = None
    weights: str = "image"
    filters: SearchFiltersBody = Field(default_factory=SearchFiltersBody)
    limit: int = 100
    offset: int = 0


def _bad(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=400, detail={"code": code, "message": message})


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


@router.post("/api/search")
def search(body: SearchBody, request: Request) -> dict:
    if body.image_query_id:
        raise _bad("image_query_not_supported", "以图搜图尚未就绪")
    if body.filters.kind not in VALID_KINDS:
        raise _bad("invalid_kind", f"不支持的素材类型：{body.filters.kind}")
    if body.weights not in {"image", "balanced"}:
        raise _bad("invalid_weights", f"不支持的匹配权重：{body.weights}")

    limit = min(max(body.limit, 1), 200)
    offset = max(body.offset, 0)
    page = search_assets(
        request.app.state.database,
        getattr(request.app.state, "vectors", None),
        getattr(request.app.state, "embedder", None),
        SearchRequest(
            query=(body.query or "").strip() or None,
            image_vector=None,
            text_weight=0.0,
            filters=SearchFilters(
                kind=body.filters.kind,
                workspace_id=body.filters.workspace_id,
                only_ready=body.filters.only_ready,
            ),
            limit=limit,
            offset=offset,
        ),
    )
    return {
        "items": [card_json(card) for card in page.items],
        "total": page.total,
        "offset": page.offset,
        "limit": page.limit,
        "semantic": page.semantic,
    }