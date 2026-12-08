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


def matches(item, patterns: list[str]) -> bool:
    text = f"{item.display_name} {item.primary_path}".lower()
    return any(pattern.lower() in text for pattern in patterns)


def evaluate_page(page, patterns: list[str]) -> tuple[int | None, float, float]:
    for rank, item in enumerate(page.items[:10], 1):
        if matches(item, patterns):
            return rank, 1.0 / rank, 1.0 / math.log2(rank + 1)
    return None, 0.0, 0.0


def evaluate(queries, db, vectors, embedder, caption_vectors, mode, expansions, facets):
    ranks, hits, ndcgs, latencies, rows = [], [], [], [], []
    for entry in queries:
        request = SearchRequest(
            query=entry["query"],
            image_vector=None,
            text_weight=0.0,
            filters=SearchFilters(),
            limit=10,
            offset=0,
            use_expansions=expansions,
            use_facets=facets,
        )
        started = time.perf_counter()
        page = search_assets(
            db,
            vectors,
            embedder,
            request,
            caption_vectors=caption_vectors,
            caption_mode=mode,
        )
        latencies.append((time.perf_counter() - started) * 1000)
        rank, _, ndcg = evaluate_page(page, entry["expect"])
        ranks.append(rank)
        hits.append(1.0 if rank is not None else 0.0)
        ndcgs.append(ndcg)
        rows.append(
            {
                "query": entry["query"],
                "rank": rank,
                "top": [item.display_name for item in page.items[:5]],
            }
        )
    return {
        "hit@10": statistics.mean(hits),
        "mrr": statistics.mean(
            [0.0 if rank is None else 1.0 / rank for rank in ranks]
        ),
        "ndcg@10": statistics.mean(ndcgs),
        "latency_ms": statistics.mean(latencies),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--queries", default="evaluation/queries.json")
    parser.add_argument(
        "--regression", default="evaluation/regression_queries.json"
    )
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--output", default="evaluation/latest-search-benchmark.json")
    args = parser.parse_args()

    settings = load_settings()
    model = next(settings.models_dir.glob("clip-cn-vit-b-16/*.pt"), None)
    if model is None:
        raise SystemExit("CLIP 模型未下载")
    embedder = ClipEmbedder(model, device=args.device)
    embedder.load()
    db = Database(settings.db_path)
    vectors = VectorStore(settings.lance_dir)
    captions = VectorStore(settings.lance_dir, table_name="captions")
    standard = json.loads(Path(args.queries).read_text(encoding="utf-8"))
    regression = json.loads(Path(args.regression).read_text(encoding="utf-8"))

    variants = {
        "baseline": (None, "off", False, False),
        "image+facets": (None, "off", True, True),
        "hybrid-rerank": (captions, "rerank", True, True),
        "hybrid-full": (captions, "full", True, True),
    }
    report: dict[str, dict] = {}
    for name, (store, mode, expansions, facets) in variants.items():
        report[name] = {
            "standard": evaluate(
                standard, db, vectors, embedder, store, mode, expansions, facets
            ),
            "regression": evaluate(
                regression, db, vectors, embedder, store, mode, expansions, facets
            ),
        }

    for name, metrics in report.items():
        for group in ("standard", "regression"):
            result = metrics[group]
            print(
                f"{name:14} {group:10} hit@10={result['hit@10']:.3f}"
                f" mrr={result['mrr']:.3f} ndcg@10={result['ndcg@10']:.3f}"
                f" latency={result['latency_ms']:.0f}ms"
            )
        for row in metrics["regression"]["rows"]:
            if row["rank"] is None:
                print(f"  MISS {row['query']}: {row['top']}")

    app_variant = "image+facets"
    best = report[app_variant]
    baseline = report["baseline"]
    failures = []
    if best["regression"]["hit@10"] < 0.75:
        failures.append("regression hit@10 < 0.75")
    if best["regression"]["mrr"] < 0.4:
        failures.append("regression MRR < 0.40")
    if best["standard"]["hit@10"] + 1e-9 < baseline["standard"]["hit@10"] - 0.02:
        failures.append("standard hit@10 比 baseline 下降超过 0.02")
    if best["standard"]["latency_ms"] > 1000:
        failures.append("standard 平均检索延迟 > 1000ms")
    print(f"\napp_variant={app_variant} failures={failures}")

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps({"app_variant": app_variant, "failures": failures, "report": report},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()