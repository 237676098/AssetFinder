import re
from dataclasses import dataclass, replace
from typing import Sequence

from ..core.assets_store import AssetCard, get_asset_cards, list_asset_cards
from ..core.db import Database
from ..core.vector_store import VectorStore
from .embedder import Embedder
from .facets import facet_boost
from .query_planner import QueryPlan, plan_query
from .text_norm import chinese_ngrams
from .vector_math import average_vectors, combine_vectors

KEYWORD_LIMIT = 50
KEYWORD_SCORE = 0.3
KEYWORD_BOOST = 0.05
KEYWORD_COUNT_BOOST = 0.005
SEMANTIC_LIMIT = 200
CAPTION_WEIGHT = 0.3
CAPTION_MIN_SCORE = 0.35
CAPTION_MODES = {"off", "rerank", "full"}


@dataclass(frozen=True)
class SearchFilters:
    kinds: frozenset[str] | None = None
    workspace_id: str | None = None
    only_ready: bool = False
    min_size: int | None = None
    max_size: int | None = None


@dataclass(frozen=True)
class SearchRequest:
    query: str | None
    image_vector: list[float] | None
    text_weight: float
    filters: SearchFilters
    limit: int = 100
    offset: int = 0
    use_expansions: bool = True
    use_facets: bool = True
    use_keyword_ngrams: bool = True
    use_vector_expansions: bool = False


@dataclass(frozen=True)
class SearchPage:
    items: list[AssetCard]
    total: int
    offset: int
    limit: int
    semantic: bool


def _matches_size(filters: SearchFilters, card: AssetCard) -> bool:
    if filters.min_size is None and filters.max_size is None:
        return True
    if card.width is None and card.height is None:
        return False
    edge = max(card.width or 0, card.height or 0)
    if filters.min_size is not None and edge < filters.min_size:
        return False
    if filters.max_size is not None and edge > filters.max_size:
        return False
    return True


def _matches_filters(filters: SearchFilters, card: AssetCard) -> bool:
    if filters.kinds and card.kind not in filters.kinds:
        return False
    if filters.workspace_id is not None and card.workspace_id != filters.workspace_id:
        return False
    if filters.only_ready and card.status != "ready":
        return False
    return _matches_size(filters, card)


def _enabled_workspace_ids(db: Database) -> set[str]:
    with db.connect() as conn:
        rows = conn.execute("select id from workspaces where enabled = 1").fetchall()
    return {row["id"] for row in rows}


def _q(value: str) -> str:
    return value.replace("'", "''")


def _filter_clauses(request: SearchRequest, alias: str = "a") -> list[str]:
    clauses = []
    if request.filters.kinds:
        values = ",".join(
            f"'{_q(kind)}'" for kind in sorted(request.filters.kinds)
        )
        clauses.append(f"{alias}.kind IN ({values})")
    if request.filters.workspace_id is not None:
        clauses.append(f"{alias}.workspace_id = '{_q(request.filters.workspace_id)}'")
    if request.filters.only_ready:
        clauses.append(f"{alias}.status = 'ready'")
    if request.filters.min_size is not None or request.filters.max_size is not None:
        clauses.append(f"({alias}.width IS NOT NULL OR {alias}.height IS NOT NULL)")
        edge = f"max(coalesce({alias}.width, 0), coalesce({alias}.height, 0))"
        if request.filters.min_size is not None:
            clauses.append(f"{edge} >= {int(request.filters.min_size)}")
        if request.filters.max_size is not None:
            clauses.append(f"{edge} <= {int(request.filters.max_size)}")
    return clauses


def _keyword_terms(
    request: SearchRequest,
    plan: QueryPlan | None,
) -> tuple[str, ...]:
    if plan is not None and request.use_expansions:
        return plan.keyword_terms
    query = (request.query or "").strip()
    if not query:
        return ()
    if request.use_keyword_ngrams:
        return (query, *chinese_ngrams(query))
    return (query,)


def _keyword_page(
    db: Database,
    request: SearchRequest,
    offset: int,
    limit: int,
    plan: QueryPlan | None = None,
) -> SearchPage:
    terms = _keyword_terms(request, plan)
    counts = _keyword_match_weights(db, request, terms=terms)
    keyword_ids = sorted(
        counts, key=lambda asset_id: (-counts[asset_id], asset_id)
    )[:200]
    by_id = get_asset_cards(db, keyword_ids)
    cards = [
        replace(
            card,
            score=min(
                1.0,
                KEYWORD_SCORE
                + KEYWORD_COUNT_BOOST * counts[card.id]
                + (facet_boost(card.meta, plan) if request.use_facets else 0.0),
            ),
        )
        for card in by_id.values()
    ]
    cards.sort(key=lambda card: (-(card.score or 0.0), card.display_name))
    return SearchPage(cards[offset : offset + limit], len(cards), offset, limit, False)


def _raw_terms(
    request: SearchRequest,
    terms: Sequence[str] | None = None,
) -> tuple[str, ...]:
    query = (request.query or "").strip().lower()
    if not query:
        return ()
    return tuple(
        dict.fromkeys(
            part.strip().lower()
            for term in (terms or (query,))
            for part in (term, *re.split(r"[\s,，、/|]+", term))
            if len(part.strip()) >= 1
        )
    )


def _keyword_match_weights(
    db: Database,
    request: SearchRequest,
    terms: Sequence[str] | None = None,
) -> dict[str, int]:
    """按命中 caption 关键词的长度加权求和。

    只匹配索引期/VLM 生成的语义 caption，不读取文件名或路径：
    文件名命名不规范时不应成为召回依据。
    """
    raw_terms = _raw_terms(request, terms)
    if not raw_terms:
        return {}
    clauses = ["w.enabled = 1", *_filter_clauses(request)]
    case_clauses = []
    params: list[str] = []
    for term in raw_terms:
        like = f"%{term}%"
        case_clauses.append(
            f"(CASE WHEN lower(a.caption) like ? THEN {len(term)} ELSE 0 END)"
        )
        params.append(like)
    sql = (
        "select a.id, ("
        + " + ".join(case_clauses)
        + ") as weight from assets a join workspaces w on w.id = a.workspace_id"
        f" where {' and '.join(clauses)}"
    )
    with db.connect() as conn:
        rows = conn.execute(sql, tuple(params)).fetchall()
    return {row["id"]: row["weight"] for row in rows if row["weight"]}


def _query_vector(
    embedder: Embedder,
    request: SearchRequest,
    plan: QueryPlan | None = None,
) -> list[float] | None:
    text_vector = None
    if request.query:
        texts = [request.query]
        if plan is not None and (
            request.use_expansions or request.use_vector_expansions
        ):
            texts.extend(plan.expansions)
        vectors = [embedder.encode_text(text) for text in texts]
        if len(vectors) == 1:
            text_vector = vectors[0]
        else:
            expansion_weight = 0.4 / max(1, len(vectors) - 1)
            weights = [0.6, *([expansion_weight] * (len(vectors) - 1))]
            text_vector = average_vectors(vectors, weights)
    if request.image_vector is not None and text_vector is not None:
        return combine_vectors(request.image_vector, text_vector, request.text_weight)
    if request.image_vector is not None:
        return combine_vectors(request.image_vector, [0.0] * len(request.image_vector), 0.0)
    if text_vector is not None:
        return combine_vectors(text_vector, [0.0] * len(text_vector), 0.0)
    return None


def search_assets(
    db: Database,
    vectors: VectorStore | None,
    embedder: Embedder | None,
    request: SearchRequest,
    caption_vectors: VectorStore | None = None,
    caption_mode: str = "rerank",
) -> SearchPage:
    if caption_mode not in CAPTION_MODES:
        raise ValueError(f"未知 caption 融合模式：{caption_mode}")
    limit = max(1, request.limit)
    offset = max(0, request.offset)
    enabled = _enabled_workspace_ids(db)
    if request.filters.workspace_id is not None and request.filters.workspace_id not in enabled:
        return SearchPage([], 0, offset, limit, False)

    plan = plan_query(request.query) if request.query else None

    if not request.query and request.image_vector is None:
        cards, total = list_asset_cards(
            db,
            kinds=request.filters.kinds,
            workspace_id=request.filters.workspace_id,
            only_ready=request.filters.only_ready,
            offset=offset,
            limit=limit,
            min_size=request.filters.min_size,
            max_size=request.filters.max_size,
        )
        return SearchPage(cards, total, offset, limit, False)

    needs_text = bool(request.query)
    if vectors is None:
        if needs_text:
            return _keyword_page(db, request, offset, limit, plan)
        return SearchPage([], 0, offset, limit, False)
    if needs_text and (embedder is None or not getattr(embedder, "ready", False)):
        return _keyword_page(db, request, offset, limit, plan)

    vector = _query_vector(embedder, request, plan)
    if vector is None:
        return SearchPage([], 0, offset, limit, False)

    workspace_ids = (
        {request.filters.workspace_id}
        if request.filters.workspace_id is not None
        else enabled
    )
    kinds = request.filters.kinds
    hits = vectors.search(
        vector,
        workspace_ids=workspace_ids,
        kinds=kinds,
        only_ready=request.filters.only_ready,
        limit=max(SEMANTIC_LIMIT, offset + limit),
    )

    caption_scores: dict[str, float] = {}
    if caption_vectors is not None and request.query and caption_mode != "off":
        for hit in caption_vectors.search(
            vector,
            workspace_ids=workspace_ids,
            kinds=kinds,
            only_ready=request.filters.only_ready,
            limit=max(SEMANTIC_LIMIT, offset + limit),
        ):
            if hit.score < CAPTION_MIN_SCORE:
                continue
            caption_scores[hit.asset_id] = min(1.0, max(0.0, hit.score))

    if caption_mode == "full":
        candidates = list(
            dict.fromkeys([hit.asset_id for hit in hits] + list(caption_scores))
        )
    else:
        candidates = [hit.asset_id for hit in hits]
    cards = {
        asset_id: card
        for asset_id, card in get_asset_cards(db, candidates).items()
        if _matches_filters(request.filters, card)
    }
    scores: dict[str, float] = {
        hit.asset_id: min(1.0, max(0.0, hit.score))
        for hit in hits
        if hit.asset_id in cards
    }
    for asset_id, score in caption_scores.items():
        if asset_id not in cards:
            continue
        if caption_mode == "full" and asset_id not in scores:
            scores[asset_id] = score * CAPTION_WEIGHT
        else:
            scores[asset_id] = min(
                1.0, scores.get(asset_id, 0.0) + score * CAPTION_WEIGHT
            )
    cards = {
        asset_id: card
        for asset_id, card in cards.items()
        if asset_id in scores
    }
    if plan is not None and request.use_facets:
        for asset_id, card in cards.items():
            scores[asset_id] = min(
                1.0, scores[asset_id] + facet_boost(card.meta, plan)
            )

    keyword_terms = _keyword_terms(request, plan)
    # 按命中关键词的长度加权排序：匹配的词越长、越多，排名越靠前。
    keyword_weights = _keyword_match_weights(db, request, terms=keyword_terms)
    keyword_ids = sorted(
        keyword_weights, key=lambda asset_id: (-keyword_weights[asset_id], asset_id)
    )[:KEYWORD_LIMIT * 8]
    missing = [asset_id for asset_id in keyword_ids if asset_id not in cards]
    cards.update(get_asset_cards(db, missing))
    for asset_id in keyword_ids:
        if asset_id not in cards:
            continue
        card = cards[asset_id]
        boost = facet_boost(card.meta, plan) if request.use_facets else 0.0
        count_boost = KEYWORD_COUNT_BOOST * keyword_weights[asset_id]
        base_score = KEYWORD_SCORE
        if asset_id in scores:
            scores[asset_id] = min(
                1.0,
                max(scores[asset_id] + KEYWORD_BOOST, base_score)
                + boost
                + count_boost,
            )
        else:
            scores[asset_id] = min(1.0, base_score + boost + count_boost)

    items = [replace(card, score=scores[asset_id]) for asset_id, card in cards.items()]
    items.sort(key=lambda card: (-(card.score or 0.0), card.display_name))
    total = len(items)
    return SearchPage(items[offset : offset + limit], total, offset, limit, True)