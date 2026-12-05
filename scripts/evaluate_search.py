import argparse
import json
import math
import statistics
import time
from pathlib import Path

from assetfinder.config import load_settings
from assetfinder.core.db import Database
from assetfinder.core.lancedb_store import VectorStore
from assetfinder.search.embedder import ClipEmbedder
from assetfinder.search.service import SearchFilters, SearchRequest, search_assets

VARIANTS = (
    ("baseline", False, False),
    ("+expand", True, False),
    ("+facet", True, True),
)


def matches(item, patterns: list[str]) -> bool:
    text = f"{item.display_name} {item.primary_path}".lower()
    return any(pattern.lower() in text for pattern in patterns)


def evaluate_page(page, patterns: list[str]) -> tuple[int | None, float, float]:
    for rank, item in enumerate(page.items[:10], 1):
        if matches(item, patterns):
            return rank, 1.0 / rank, 1.0 / math.log2(rank + 1)
    return None, 0.0, 0.0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queries", default="evaluation/queries.json")
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    settings = load_settings()
    model = next(settings.models_dir.glob("clip-cn-vit-b-16/*.pt"), None)
    if model is None:
        raise SystemExit("CLIP 模型未下载")
    embedder = ClipEmbedder(model, device=args.device)
    embedder.load()
    db = Database(settings.db_path)
    vectors = VectorStore(settings.lance_dir)
    queries = json.loads(Path(args.queries).read_text(encoding="utf-8"))

    summary: dict[str, dict] = {}
    details: dict[str, list] = {}
    for name, expansions, facets in VARIANTS:
        ranks = []
        hits = []
        ndcgs = []
        latencies = []
        rows = []
        for item in queries:
            request = SearchRequest(
                query=item["query"],
                image_vector=None,
                text_weight=0.0,
                filters=SearchFilters(),
                limit=args.limit,
                offset=0,
                use_expansions=expansions,
                use_facets=facets,
            )
            started = time.perf_counter()
            page = search_assets(db, vectors, embedder, request)
            latencies.append((time.perf_counter() - started) * 1000)
            rank, mrr, ndcg = evaluate_page(page, item["expect"])
            ranks.append(rank)
            hits.append(1.0 if rank is not None else 0.0)
            ndcgs.append(ndcg)
            rows.append(
                {
                    "query": item["query"],
                    "rank": rank,
                    "top": [entry.display_name for entry in page.items[:5]],
                }
            )
        summary[name] = {
            "hit@10": statistics.mean(hits),
            "mrr": statistics.mean([0.0 if r is None else 1.0 / r for r in ranks]),
            "ndcg@10": statistics.mean(ndcgs),
            "latency_ms": statistics.mean(latencies),
        }
        details[name] = rows

    print("VARIANT      HIT@10   MRR     NDCG@10  AVG_MS")
    for name in summary:
        row = summary[name]
        print(
            f"{name:12s} {row['hit@10']:.3f}   {row['mrr']:.3f}   "
            f"{row['ndcg@10']:.3f}   {row['latency_ms']:.1f}"
        )
    print("\nMISSES (+facet):")
    for row in details["+facet"]:
        if row["rank"] is None:
            print(f"- {row['query']} -> {row['top']}")

    output = {
        "settings": {"data_dir": str(settings.data_dir), "queries": len(queries)},
        "variants": summary,
        "details": details,
    }
    out_path = Path("evaluation/latest-results.json")
    out_path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nwritten {out_path}")


if __name__ == "__main__":
    main()
