import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def _image(path: Path, size: tuple[int, int], painter) -> None:
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    painter(ImageDraw.Draw(image))
    image.save(path)


def main(target: str) -> None:
    root = Path(target).expanduser().resolve() / "样例"
    root.mkdir(parents=True, exist_ok=True)

    _image(
        root / "木箱.png",
        (256, 256),
        lambda draw: (
            draw.rectangle((40, 80, 216, 220), fill=(139, 90, 43, 255)),
            draw.line((40, 150, 216, 150), fill=(90, 58, 28, 255), width=6),
        ),
    )
    _image(
        root / "火焰.png",
        (256, 256),
        lambda draw: (
            draw.polygon([(128, 20), (196, 150), (128, 230), (60, 150)], fill=(255, 120, 20, 255)),
            draw.polygon([(128, 90), (168, 160), (128, 205), (88, 160)], fill=(255, 210, 80, 255)),
        ),
    )
    _image(
        root / "墙面海报.png",
        (192, 256),
        lambda draw: (
            draw.rectangle((8, 8, 184, 248), fill=(20, 50, 120, 255)),
            draw.rectangle((28, 40, 164, 140), fill=(240, 240, 240, 255)),
            draw.rectangle((28, 170, 164, 210), fill=(255, 200, 60, 255)),
        ),
    )

    frames = []
    for index in range(3):
        frame = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
        draw = ImageDraw.Draw(frame)
        draw.ellipse((40 - index * 6, 60 - index * 14, 88 + index * 6, 108), fill=(255, 140 - index * 30, 0, 255))
        frames.append(frame)
    frames[0].save(
        root / "anim_呼吸火焰.png",
        save_all=True,
        append_images=frames[1:],
        duration=120,
        loop=0,
    )

    (root / "hero.atlas").write_text(
        "hero.png\n"
        "size: 64,64\n"
        "format: RGBA8888\n"
        "filter: Linear,Linear\n"
        "repeat: none\n"
        "body\n"
        "  rotate: false\n"
        "  xy: 0, 0\n"
        "  size: 32, 32\n"
        "  orig: 32, 32\n"
        "  offset: 0, 0\n"
        "head\n"
        "  rotate: false\n"
        "  xy: 32, 0\n"
        "  size: 24, 24\n"
        "  orig: 24, 24\n"
        "  offset: 0, 0\n",
        encoding="utf-8",
    )
    _image(
        root / "hero.png",
        (64, 64),
        lambda draw: (
            draw.rectangle((0, 0, 31, 31), fill=(80, 200, 120, 255)),
            draw.ellipse((34, 2, 54, 22), fill=(250, 220, 90, 255)),
        ),
    )
    (root / "hero.json").write_text(
        json.dumps(
            {
                "skeleton": {"version": "4.1.24", "hash": "sample"},
                "animations": {"idle": {}, "run": {}},
                "skins": [{"name": "default", "attachments": {}}],
                "slots": [{"name": "body"}, {"name": "head"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    for path in sorted(root.iterdir()):
        print(path)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python scripts/make_samples.py <target-dir>")
    main(sys.argv[1])