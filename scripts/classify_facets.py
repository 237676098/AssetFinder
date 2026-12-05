import argparse
import json
import sys
import time
from pathlib import Path

from assetfinder.config import load_settings
from assetfinder.core.assets_store import update_asset_meta
from assetfinder.core.db import Database
from assetfinder.core.lancedb_store import VectorStore
from assetfinder.search.embedder import ClipEmbedder
from assetfinder.search.facet_lexicon import lexical_facets
from assetfinder.search.facets import FACET_PROMPTS, FACET_VERSION, classify_facets
from assetfinder.search.vector_math import average_vectors


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--kind", default=None)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--device", default="cpu")
    args = parser.parse_args()

    settings = load_settings()
    manifest_file = next(settings.models_dir.glob("clip-cn-vit-b-16/*.pt"), None)
    if manifest_file is None:
        raise SystemExit("CLIP 模型未下载")
    embedder = ClipEmbedder(manifest_file, device=args.device)
    embedder.load()
    print("model ready", flush=True)

    vectors: dict[str, dict[str, list[float]]] = {}
    for group, labels in FACET_PROMPTS.items():
        vectors[group] = {}
        for label, prompts in labels.items():
            encoded = [embedder.encode_text(prompt) for prompt in prompts]
            vectors[group][label] = average_vectors(encoded, [1.0] * len(encoded))

    db = Database(settings.db_path)
    store = VectorStore(settings.lance_dir)
    image_vectors = store.all_vectors()
    sql = (
        "select id, kind, display_name, primary_path, meta"
        " from assets where embedding_version is not null"
    )
    params: list = []
    if args.kind:
        sql += " and kind = ?"
        params.append(args.kind)
    with db.connect() as conn:
        rows = [dict(row) for row in conn.execute(sql, tuple(params))]
    if args.limit:
        rows = rows[: args.limit]

    started = time.time()
    updated = 0
    for index, row in enumerate(rows, 1):
        vector = image_vectors.get(row["id"])
        if vector is None:
            continue
        meta = json.loads(row["meta"])
        existing = meta.get("facets") or {}
        if not args.force and existing.get("version") == FACET_VERSION:
            continue
        animations = tuple(meta.get("animations") or ())
        lexical = lexical_facets(
            row["display_name"], row["primary_path"], animations
        )
        facets = classify_facets(vector, vectors, lexical)
        meta["facets"] = facets
        update_asset_meta(db, row["id"], meta)
        updated += 1
        if index % 100 == 0:
            print(
                f"{index}/{len(rows)} updated={updated} elapsed={time.time()-started:.1f}s",
                flush=True,
            )
    print(f"done total={len(rows)} updated={updated}", flush=True)


if __name__ == "__main__":
    main()
