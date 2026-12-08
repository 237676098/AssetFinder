import argparse
import json
import os
from pathlib import Path

from PIL import Image, ImageStat

from assetfinder.config import load_settings
from assetfinder.core.db import Database
from assetfinder.spine_render import SpineRenderer

BLANK_ALPHA_MEAN = 0.5
INCOMPLETE_RATIO = 0.5


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="evaluation/latest-render-benchmark.json")
    parser.add_argument("--max-blank-rate", type=float, default=0.01)
    parser.add_argument("--max-incomplete-rate", type=float, default=0.05)
    parser.add_argument("--rerender-blanks", action="store_true")
    args = parser.parse_args()

    settings = load_settings()
    db = Database(settings.db_path)
    thumbs = settings.thumbnails_dir
    renderer = SpineRenderer(settings.spine_render_service)
    with db.connect() as conn:
        rows = conn.execute(
            "select display_name, thumbnail_key, related_paths, meta from assets"
            " where kind = 'spine' and status = 'ready'"
        ).fetchall()

    blank: list[dict] = []
    missing: list[str] = []
    rerendered = 0
    remain: list[dict] = []
    frame_known = 0
    incomplete: list[dict] = []
    for row in rows:
        meta = json.loads(row["meta"] or "{}")
        chosen_alpha = meta.get("render_alpha")
        max_alpha = meta.get("render_max_alpha")
        if isinstance(chosen_alpha, (int, float)) and isinstance(max_alpha, (int, float)) and max_alpha > 0:
            frame_known += 1
            ratio = chosen_alpha / max_alpha
            if ratio < INCOMPLETE_RATIO:
                incomplete.append(
                    {
                        "name": row["display_name"],
                        "ratio": round(ratio, 3),
                        "chosen": chosen_alpha,
                        "max": max_alpha,
                        "animation": meta.get("render_animation"),
                    }
                )
        key = row["thumbnail_key"]
        if not key:
            missing.append(row["display_name"])
            continue
        path = thumbs / key
        if not path.is_file():
            missing.append(row["display_name"])
            continue
        with Image.open(path) as image:
            alpha = image.convert("RGBA").getchannel("A")
        mean = float(ImageStat.Stat(alpha).mean[0])
        if mean < BLANK_ALPHA_MEAN:
            blank.append({"name": row["display_name"], "alpha_mean": round(mean, 3)})
            if args.rerender_blanks:
                paths = [Path(p) for p in json.loads(row["related_paths"])]
                json_path = next(p for p in paths if p.suffix.lower() == ".json")
                atlas_path = next(
                    p
                    for p in paths
                    if p.name.lower().endswith((".atlas", ".atlas.txt"))
                )
                out = settings.tmp_dir / f"{row['thumbnail_key']}.bench.png"
                renderer.render(json_path, atlas_path, out, size=256)
                with Image.open(out) as rendered:
                    rendered_alpha = rendered.convert("RGBA").getchannel("A")
                rerendered_mean = float(ImageStat.Stat(rendered_alpha).mean[0])
                if rerendered_mean >= BLANK_ALPHA_MEAN:
                    rerendered += 1
                else:
                    remain.append(
                        {"name": row["display_name"], "alpha_mean": round(rerendered_mean, 3)}
                    )

    total = len(rows)
    rate = len(blank) / max(total, 1)
    final_rate = len(remain) / max(total, 1) if args.rerender_blanks else rate
    incomplete_rate = len(incomplete) / max(frame_known, 1)
    report = {
        "ready_spines": total,
        "blank": len(blank),
        "missing": len(missing),
        "blank_rate": round(final_rate, 4),
        "initial_blank_rate": round(rate, 4),
        "rerendered": rerendered,
        "frame_known": frame_known,
        "incomplete": len(incomplete),
        "incomplete_rate": round(incomplete_rate, 4) if frame_known else None,
        "blank_samples": blank[:30],
        "remain_samples": remain[:30],
        "incomplete_samples": incomplete[:30],
        "missing_samples": missing[:30],
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    Path(args.output).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    failures = []
    if final_rate > args.max_blank_rate:
        failures.append(
            f"Spine 空白缩略图比例 {final_rate:.2%} > {args.max_blank_rate:.2%}"
        )
    if missing:
        failures.append(f"存在 {len(missing)} 个缺失缩略图文件")
    if frame_known and incomplete_rate > args.max_incomplete_rate:
        failures.append(
            f"Spine 不完整代表帧比例 {incomplete_rate:.2%}"
            f" > {args.max_incomplete_rate:.2%}"
        )
    if failures:
        print("FAIL:", failures)
        raise SystemExit(1)


if __name__ == "__main__":
    main()