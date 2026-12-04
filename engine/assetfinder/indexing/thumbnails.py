import math
from pathlib import Path

from PIL import Image

from .spine import AtlasData, AtlasRegion, crop_region

THUMB_SIZE = 256
PREVIEW_COLUMNS = 4
PREVIEW_MAX_REGIONS = 12


class PreviewError(RuntimeError):
    pass


def _resize_contain(image: Image.Image, size: int = THUMB_SIZE) -> Image.Image:
    converted = image.convert("RGBA")
    scale = min(size / converted.width, size / converted.height)
    target = (max(1, round(converted.width * scale)), max(1, round(converted.height * scale)))
    return converted.resize(target, Image.Resampling.LANCZOS)


def _fit_contain(image: Image.Image, size: int = THUMB_SIZE) -> Image.Image:
    resized = _resize_contain(image, size)
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    canvas.alpha_composite(
        resized,
        ((size - resized.width) // 2, (size - resized.height) // 2),
    )
    return canvas


def _open_image(path: Path) -> Image.Image:
    try:
        image = Image.open(path)
        image.load()
        return image
    except Exception as exc:
        raise PreviewError(f"无法解码图片：{path}") from exc


def make_image_thumbnail(path: Path) -> Image.Image:
    return _resize_contain(_open_image(path))


def make_apng_thumbnail(path: Path) -> Image.Image:
    try:
        with Image.open(path) as image:
            frames = int(getattr(image, "n_frames", 1))
            if frames <= 1:
                image.load()
                return _fit_contain(image)
            indexes = [0, frames // 2, frames - 1]
            canvas = Image.new("RGBA", (THUMB_SIZE * 3, THUMB_SIZE), (0, 0, 0, 0))
            for position, index in enumerate(indexes):
                image.seek(index)
                panel = _fit_contain(image)
                canvas.alpha_composite(panel, (position * THUMB_SIZE, 0))
            return canvas
    except PreviewError:
        raise
    except Exception as exc:
        raise PreviewError(f"无法解析动态图：{path}") from exc


def _page_image(base_dir: Path, page: str) -> Image.Image | None:
    path = (base_dir / page).resolve()
    if not path.is_relative_to(base_dir.resolve()) or not path.is_file():
        return None
    try:
        image = Image.open(path)
        image.load()
        return image.convert("RGBA")
    except Exception:
        return None


def _sorted_regions(atlas: AtlasData) -> list[AtlasRegion]:
    return sorted(atlas.regions, key=lambda region: region.width * region.height, reverse=True)


def make_spine_thumbnail(atlas: AtlasData, base_dir: Path) -> Image.Image:
    for region in _sorted_regions(atlas):
        page = _page_image(base_dir, region.page)
        if page is None:
            continue
        return _fit_contain(crop_region(page, region))
    raise PreviewError(f"Spine 图集缺少可用贴图：{base_dir}")


def make_spine_preview(atlas: AtlasData, base_dir: Path) -> Image.Image:
    pages: dict[str, Image.Image | None] = {}
    panels: list[Image.Image] = []
    for region in _sorted_regions(atlas)[:PREVIEW_MAX_REGIONS]:
        if region.page not in pages:
            pages[region.page] = _page_image(base_dir, region.page)
        page = pages[region.page]
        if page is None:
            continue
        panels.append(_fit_contain(crop_region(page, region)))

    if not panels:
        raise PreviewError(f"Spine 图集缺少可用贴图：{base_dir}")

    rows = math.ceil(len(panels) / PREVIEW_COLUMNS)
    canvas = Image.new(
        "RGBA",
        (THUMB_SIZE * PREVIEW_COLUMNS, THUMB_SIZE * rows),
        (0, 0, 0, 0),
    )
    for index, panel in enumerate(panels):
        column = index % PREVIEW_COLUMNS
        row = index // PREVIEW_COLUMNS
        canvas.alpha_composite(panel, (column * THUMB_SIZE, row * THUMB_SIZE))
    return canvas


def save_webp(image: Image.Image, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out, "WEBP", quality=85, method=6)


def save_png(image: Image.Image, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    image.save(out, "PNG")