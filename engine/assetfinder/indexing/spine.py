import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

HEADER_KEYS = {"size", "format", "filter", "repeat", "pma", "scale"}


@dataclass(frozen=True)
class SpineMeta:
    version: str | None
    animations: tuple[str, ...]
    skins: tuple[str, ...]
    slots: tuple[str, ...]


@dataclass(frozen=True)
class AtlasPage:
    name: str
    width: int
    height: int
    premultiplied: bool | None = None


@dataclass(frozen=True)
class AtlasRegion:
    name: str
    page: str
    x: int
    y: int
    width: int
    height: int
    rotate: bool


@dataclass(frozen=True)
class AtlasData:
    pages: tuple[AtlasPage, ...]
    regions: tuple[AtlasRegion, ...]


def _names(value, key: str) -> tuple[str, ...]:
    if isinstance(value, dict):
        return tuple(str(name) for name in value)
    if isinstance(value, list):
        names = []
        for item in value:
            if isinstance(item, dict):
                if item.get("name") is not None:
                    names.append(str(item["name"]))
            else:
                names.append(str(item))
        return tuple(names)
    return ()


def parse_spine_json(path: Path) -> SpineMeta:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "skeleton" not in data:
        raise ValueError("不是 Spine 骨架 JSON")
    skeleton = data.get("skeleton")
    version = None
    if isinstance(skeleton, dict):
        raw_version = skeleton.get("version") or skeleton.get("spine")
        if raw_version is not None:
            version = str(raw_version)
    return SpineMeta(
        version=version,
        animations=_names(data.get("animations"), "animations"),
        skins=_names(data.get("skins"), "skins"),
        slots=_names(data.get("slots"), "slots"),
    )


def parse_skel_version(path: Path) -> str | None:
    data = Path(path).read_bytes()
    if not data:
        return None
    length = data[0]
    if length == 0 or len(data) < 1 + length:
        return None
    try:
        return data[1 : 1 + length].decode("utf-8")
    except UnicodeDecodeError:
        return None


def _pair(value: str, default: tuple[int, int] = (0, 0)) -> tuple[int, int]:
    try:
        left, right = value.split(",", 1)
        return int(float(left.strip())), int(float(right.strip()))
    except (AttributeError, ValueError):
        return default


def _build_region(page: str | None, name: str, attrs: dict[str, str]) -> AtlasRegion | None:
    if page is None or "xy" not in attrs or "size" not in attrs:
        return None
    x, y = _pair(attrs["xy"])
    width, height = _pair(attrs["size"])
    return AtlasRegion(
        name=name,
        page=page,
        x=x,
        y=y,
        width=width,
        height=height,
        rotate=attrs.get("rotate", "false").strip().lower() == "true",
    )


def parse_atlas(path: Path) -> AtlasData:
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    page_names: list[str] = []
    page_sizes: dict[str, tuple[int, int]] = {}
    page_alpha: dict[str, bool] = {}
    regions: list[AtlasRegion] = []
    current_page: str | None = None
    region_name: str | None = None
    region_attrs: dict[str, str] = {}

    def flush_region() -> None:
        nonlocal region_name, region_attrs
        if region_name is not None:
            region = _build_region(current_page, region_name, region_attrs)
            if region is not None:
                regions.append(region)
        region_name = None
        region_attrs = {}

    def next_nonblank(start: int) -> str | None:
        for line in lines[start:]:
            if line.strip():
                return line
        return None

    for index, raw in enumerate(lines):
        if not raw.strip():
            continue
        if raw[0].isspace():
            key, _, value = raw.strip().partition(":")
            if region_name is not None and key:
                region_attrs[key.strip()] = value.strip()
            continue

        line = raw.strip()
        following = next_nonblank(index + 1)
        if following is not None and following[0].isspace():
            flush_region()
            region_name = line
            region_attrs = {}
            continue

        if ":" in line:
            key, _, value = line.partition(":")
            if key.strip() in HEADER_KEYS and current_page is not None:
                if key.strip() == "size":
                    page_sizes[current_page] = _pair(value)
                elif key.strip() == "pma":
                    page_alpha[current_page] = value.strip().lower() == "true"
                continue

        flush_region()
        current_page = line
        page_names.append(line)

    flush_region()

    pages = tuple(
        AtlasPage(
            name=name,
            width=page_sizes.get(name, (0, 0))[0],
            height=page_sizes.get(name, (0, 0))[1],
            premultiplied=page_alpha.get(name),
        )
        for name in page_names
    )
    return AtlasData(pages=pages, regions=tuple(regions))


def runtime_atlas_text(text: str) -> str:
    """Drop page headers the 3.8 runtimes cannot parse themselves."""
    kept = []
    for line in text.splitlines():
        stripped = line.strip().lower()
        if not line[:1].isspace() and (stripped.startswith("pma:") or stripped.startswith("scale:")):
            continue
        kept.append(line)
    return "\n".join(kept)


def detect_premultiplied_alpha(atlas: AtlasData, base_dir: Path) -> bool | None:
    declared = {page.premultiplied for page in atlas.pages if page.premultiplied is not None}
    if declared:
        return True in declared

    semi = 0
    opaque_over = 0
    for page in atlas.pages[:2]:
        path = (base_dir / page.name).resolve()
        try:
            with Image.open(path) as image:
                image = image.convert("RGBA")
                image.thumbnail((192, 192))
                pixels = image.tobytes()
        except OSError:
            continue
        for offset in range(0, len(pixels), 4):
            alpha = pixels[offset + 3]
            if alpha <= 2 or alpha >= 253:
                continue
            semi += 1
            if max(pixels[offset], pixels[offset + 1], pixels[offset + 2]) > alpha + 2:
                opaque_over += 1
    if semi < 200:
        return None
    return opaque_over / semi < 0.02


def crop_region(page_image: Image.Image, region: AtlasRegion) -> Image.Image:
    box = (region.x, region.y, region.x + region.width, region.y + region.height)
    cropped = page_image.crop(box)
    if region.rotate:
        cropped = cropped.transpose(Image.Transpose.ROTATE_90)
    return cropped.convert("RGBA")