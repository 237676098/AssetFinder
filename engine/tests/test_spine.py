import json

from PIL import Image

from assetfinder.indexing.spine import (
    crop_region,
    detect_premultiplied_alpha,
    parse_atlas,
    parse_skel_version,
    parse_spine_json,
    runtime_atlas_text,
)


def test_parse_spine_json(tmp_path):
    p = tmp_path / "hero.json"
    p.write_text(
        json.dumps(
            {
                "skeleton": {"version": "4.1.24", "hash": "x"},
                "animations": {"idle": {}, "run": {}},
                "skins": [{"name": "default", "attachments": {}}],
                "slots": [{"name": "body", "bone": "root"}],
            }
        ),
        encoding="utf-8",
    )
    meta = parse_spine_json(p)
    assert meta.version == "4.1.24"
    assert meta.animations == ("idle", "run")
    assert meta.skins == ("default",)
    assert meta.slots == ("body",)


def test_parse_skel_version(tmp_path):
    p = tmp_path / "hero.skel"
    version = b"4.2.31"
    p.write_bytes(bytes([len(version)]) + version + b"\x00\x01")
    assert parse_skel_version(p) == "4.2.31"


def _atlas_with_page(tmp_path, pma: bool | None) -> "AtlasData":
    extra = "pma: true\n" if pma else ""
    atlas = tmp_path / "hero.atlas"
    atlas.write_text(
        "hero.png\n"
        "size: 32,32\n"
        "format: RGBA8888\n"
        "filter: Linear,Linear\n"
        "repeat: none\n"
        f"{extra}"
        "body\n"
        "  rotate: false\n"
        "  xy: 0, 0\n"
        "  size: 16, 16\n"
        "  orig: 16, 16\n"
        "  offset: 0, 0\n",
        encoding="utf-8",
    )
    return parse_atlas(atlas)


def _alpha_page(path, premultiplied: bool) -> None:
    image = Image.new("RGBA", (32, 32))
    pixels = []
    for index in range(32 * 32):
        alpha = 30 + index % 200
        red, green, blue = 240, 120, 80
        if premultiplied:
            red, green, blue = (red * alpha // 255, green * alpha // 255, blue * alpha // 255)
        pixels.append((red, green, blue, alpha))
    image.putdata(pixels)
    image.save(path)


def test_atlas_pma_header(tmp_path):
    atlas = _atlas_with_page(tmp_path, pma=True)
    assert atlas.pages[0].premultiplied is True


def test_detect_premultiplied_alpha(tmp_path):
    atlas = _atlas_with_page(tmp_path, pma=False)
    _alpha_page(tmp_path / "hero.png", premultiplied=False)
    assert detect_premultiplied_alpha(atlas, tmp_path) is False

    _alpha_page(tmp_path / "hero.png", premultiplied=True)
    assert detect_premultiplied_alpha(atlas, tmp_path) is True


def test_runtime_atlas_text_strips_unsupported_headers():
    text = "hero.png\nsize: 32,32\npma: true\nscale: 0.5\nbody\n  pma: keep\n"
    cleaned = runtime_atlas_text(text)
    assert "pma: true" not in cleaned and "scale:" not in cleaned
    assert "  pma: keep" in cleaned


def test_atlas_regions_and_rotate(tmp_path):
    atlas = tmp_path / "hero.atlas"
    atlas.write_text(
        "hero.png\n"
        "size: 64,64\n"
        "format: RGBA8888\n"
        "filter: Linear,Linear\n"
        "repeat: none\n"
        "body\n"
        "  rotate: true\n"
        "  xy: 2, 4\n"
        "  size: 20, 10\n"
        "  orig: 10, 20\n"
        "  offset: 0, 0\n"
        "head\n"
        "  rotate: false\n"
        "  xy: 30, 4\n"
        "  size: 8, 8\n"
        "  orig: 8, 8\n"
        "  offset: 0, 0\n",
        encoding="utf-8",
    )
    data = parse_atlas(atlas)
    assert data.pages[0].name == "hero.png"
    assert data.pages[0].width == 64 and data.pages[0].height == 64
    body = next(r for r in data.regions if r.name == "body")
    assert (body.x, body.y, body.width, body.height, body.rotate) == (2, 4, 20, 10, True)
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    cropped = crop_region(img, body)
    assert cropped.size == (10, 20)