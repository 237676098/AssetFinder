import argparse
import json
import statistics
from pathlib import Path

from assetfinder.config import load_settings
from assetfinder.core.db import Database
from assetfinder.core.lancedb_store import VectorStore
from assetfinder.search.embedder import ClipEmbedder
from assetfinder.vlm.annotator import VLM_VERSION

TOP_K = 50


def _ranks(asset_ids, texts, embedder, vectors, enabled_ids):
    ranks = []
    for asset_id, text in zip(asset_ids, texts):
        vector = embedder.encode_text(text)
        hits = vectors.search(
            vector,
            workspace_ids=enabled_ids,
            kinds=None,
            only_ready=True,
            limit=TOP_K,
        )
        rank = next(
            (index + 1 for index, hit in enumerate(hits) if hit.asset_id == asset_id),
            None,
        )
        ranks.append(rank)
    return ranks


def _metrics(ranks):
    hits = [1.0 if rank and rank <= 10 else 0.0 for rank in ranks]
    return {
        "count": len(ranks),
        "hit@10": statistics.mean(hits) if hits else 0.0,
        "mrr": statistics.mean(
            [0.0 if rank is None else 1.0 / rank for rank in ranks]
        ) if ranks else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=500)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--output", default="evaluation/latest-caption-benchmark.json")
    args = parser.parse_args()

    settings = load_settings()
    model = next(settings.models_dir.glob("clip-cn-vit-b-16/*.pt"), None)
    if model is None:
        raise SystemExit("CLIP 模型未下载")
    embedder = ClipEmbedder(model, device=args.device)
    embedder.load()
    db = Database(settings.db_path)
    vectors = VectorStore(settings.lance_dir)
    with db.connect() as conn:
        enabled_ids = {
            row["id"]
            for row in conn.execute("select id from workspaces where enabled = 1")
        }
        rows = conn.execute(
            "select id, kind, meta from assets"
            " where vlm_version = ? and status = 'ready'"
            " order by id limit ?",
            (VLM_VERSION, args.limit),
        ).fetchall()

    asset_ids: list[str] = []
    kinds: list[str] = []
    subjects: list[str] = []
    captions: list[str] = []
    for row in rows:
        meta = json.loads(row["meta"] or "{}")
        annotation = meta.get("vlm") if isinstance(meta.get("vlm"), dict) else {}
        subject = str(annotation.get("subject", "")).strip()
        caption = str(annotation.get("caption_zh", "")).strip()
        if not subject and not caption:
            continue
        asset_ids.append(row["id"])
        kinds.append(row["kind"])
        subjects.append(subject or caption)
        captions.append(caption or subject)

    subject_ranks = _ranks(asset_ids, subjects, embedder, vectors, enabled_ids)
    caption_ranks = _ranks(asset_ids, captions, embedder, vectors, enabled_ids)
    report = {
        "vlm_version": VLM_VERSION,
        "subject": _metrics(subject_ranks),
        "caption": _metrics(caption_ranks),
        "by_kind": {},
    }
    for kind in sorted(set(kinds)):
        indexes = [index for index, value in enumerate(kinds) if value == kind]
        report["by_kind"][kind] = {
            "count": len(indexes),
            "subject": _metrics([subject_ranks[index] for index in indexes]),
            "caption": _metrics([caption_ranks[index] for index in indexes]),
        }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    Path(args.output).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()