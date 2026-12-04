import pytest
from PIL import Image, ImageDraw

from assetfinder.indexing.spine import parse_atlas
from assetfinder.indexing.thumbnails import (
    PreviewError,
    make_apng_thumbnail,
    make_image_thumbnail,
    make_spine_preview,
    make_spine_thumbnail,
)


def test_image_thumbnail_contain(tmp_path):
    p = tmp_path / "wide.png"
    Image.new("RGB", (512, 128), "red").save(p)
    thumb = make_image_thumbnail(p)
    assert thumb.mode == "RGBA"
    assert max(thumb.size) <= 256
    assert thumb.size == (256, 64)


def test_apng_thumbnail_has_three_panels(tmp_path):
    frames = [Image.new("RGBA", (8, 8), (i * 60, 0, 0, 255)) for i in range(3)]
    p = tmp_path / "a.png"
    frames[0].save(p, save_all=True, append_images=frames[1:])
    thumb = make_apng_thumbnail(p)
    assert thumb.size == (768, 256)
    assert thumb.getpixel((10, 10))[0] == 0
    assert thumb.getpixel((768 - 10, 10))[0] == 120


def _spine_fixture(tmp_path):
    atlas_path = tmp_path / "hero.atlas"
    atlas_path.write_text(
        "hero.png\n"
        "size: 32,32\n"
        "format: RGBA8888\n"
        "filter: Linear,Linear\n"
        "repeat: none\n"
        "big\n"
        "  rotate: false\n"
        "  xy: 0, 0\n"
        "  size: 16, 16\n"
        "  orig: 16, 16\n"
        "  offset: 0, 0\n"
        "small\n"
        "  rotate: false\n"
        "  xy: 16, 16\n"
        "  size: 8, 8\n"
        "  orig: 8, 8\n"
        "  offset: 0, 0\n",
        encoding="utf-8",
    )
    page = Image.new("RGBA", (32, 32), (0, 0, 255, 255))
    ImageDraw.Draw(page).rectangle((0, 0, 15, 15), fill=(255, 0, 0, 255))
    page.save(tmp_path / "hero.png")
    return parse_atlas(atlas_path)


def test_spine_thumbnail_picks_largest_region(tmp_path):
    atlas = _spine_fixture(tmp_path)
    thumb = make_spine_thumbnail(atlas, tmp_path)
    assert max(thumb.size) <= 256
    reds = [thumb.getpixel((x, y)) for x in range(0, thumb.size[0], 8) for y in range(0, thumb.size[1], 8)]
    assert any(pixel[0] > 200 and pixel[1] < 60 for pixel in reds)


def test_spine_preview_puts_regions_in_grid(tmp_path):
    atlas = _spine_fixture(tmp_path)
    preview = make_spine_preview(atlas, tmp_path)
    assert preview.size == (1024, 256)
    assert preview.getpixel((10, 10))[0] > 200


def test_corrupt_image_raises_preview_error(tmp_path):
    p = tmp_path / "bad.png"
    p.write_bytes(b"not an image")
    with pytest.raises(PreviewError):
        make_image_thumbnail(p)


def test_large_image_is_downscaled(tmp_path):
    p = tmp_path / "big.png"
    Image.new("RGB", (3000, 2000), "blue").save(p)
    assert max(make_image_thumbnail(p).size) == 256