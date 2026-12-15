import fnmatch
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal, Sequence

from .spine import parse_atlas, parse_spine_json

AssetKind = Literal["image", "apng", "spine"]

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
SKIP_DIR_NAMES = {"node_modules", "__pycache__"}
PROGRESS_EVERY = 1000
# Cocos/editor sidecar and non-asset files are never indexed.
SKIP_FILE_SUFFIXES = {
    ".meta",
    ".prefab",
    ".anim",
    ".mp4",
    ".mov",
    ".mp3",
    ".zip",
    ".psd",
    ".db",
    ".db-journal",
}


@dataclass(frozen=True)
class DiscoveredAsset:
    kind: AssetKind
    primary_path: Path
    related_paths: tuple[Path, ...]
    display_name: str


def _excluded(path: Path, root: Path, patterns: Sequence[str]) -> bool:
    relative = path.relative_to(root).as_posix()
    for pattern in patterns:
        if fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(path.name, pattern):
            return True
        if path.is_dir() and fnmatch.fnmatch(relative + "/", pattern):
            return True
    return False


def _walk_files(
    root: Path,
    exclude_globs: Sequence[str],
    on_scan: Callable[[int], None] | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> list[Path]:
    files: list[Path] = []
    stack = [root]
    seen = 0
    while stack:
        directory = stack.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError:
            continue
        for entry in entries:
            seen += 1
            if seen % PROGRESS_EVERY == 0:
                if on_scan is not None:
                    on_scan(seen)
                if checkpoint is not None:
                    checkpoint()
            path = Path(entry.path)
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                if path.name.startswith(".") or path.name in SKIP_DIR_NAMES:
                    continue
                if _excluded(path, root, exclude_globs):
                    continue
                stack.append(path)
            elif entry.is_file(follow_symlinks=False):
                if path.name.startswith(".") or _excluded(path, root, exclude_globs):
                    continue
                if path.suffix.lower() in SKIP_FILE_SUFFIXES:
                    continue
                files.append(path)
    if on_scan is not None:
        on_scan(seen)
    return sorted(files)


def _valid_spine_json(path: Path) -> bool:
    try:
        parse_spine_json(path)
        return True
    except (OSError, ValueError):
        return False


def _atlas_base(path: Path) -> str:
    name = path.name
    if name.lower().endswith(".atlas.txt"):
        return name[: -len(".atlas.txt")]
    return path.stem


def _is_atlas(path: Path) -> bool:
    name = path.name.lower()
    return name.endswith(".atlas") or name.endswith(".atlas.txt")


def _discover_spine(atlas_path: Path, files: set[Path]) -> tuple[DiscoveredAsset | None, set[Path]]:
    base = _atlas_base(atlas_path)
    json_path = atlas_path.parent / f"{base}.json"
    skel_path = atlas_path.parent / f"{base}.skel"

    json_ok = json_path in files and _valid_spine_json(json_path)
    skel_ok = skel_path in files
    if not json_ok and not skel_ok:
        return None, set()

    primary = json_path if json_ok else skel_path
    try:
        atlas = parse_atlas(atlas_path)
    except (OSError, ValueError):
        atlas = None

    related = {atlas_path}
    if json_ok:
        related.add(json_path)
    if skel_ok:
        related.add(skel_path)
    if atlas is not None:
        for page in atlas.pages:
            # 图集里的贴图路径可能带子目录或 `..`；只做词法归一化，
            # 避免对每个文件调用 resolve() 产生的额外磁盘访问。
            page_path = Path(os.path.normpath(atlas_path.parent / page.name))
            if page_path in files:
                related.add(page_path)

    asset = DiscoveredAsset(
        kind="spine",
        primary_path=primary,
        related_paths=tuple(sorted(related, key=lambda path: path.as_posix())),
        display_name=primary.stem,
    )
    return asset, set(related)


def discover_workspace(
    root: Path,
    exclude_globs: Sequence[str],
    *,
    on_scan: Callable[[int], None] | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> list[DiscoveredAsset]:
    root = Path(root).resolve()
    files = _walk_files(root, exclude_globs, on_scan=on_scan, checkpoint=checkpoint)
    file_set = set(files)

    assets: list[DiscoveredAsset] = []
    claimed: set[Path] = set()
    for index, path in enumerate(files):
        if index % PROGRESS_EVERY == 0 and checkpoint is not None:
            checkpoint()
        if not _is_atlas(path):
            continue
        asset, spine_files = _discover_spine(path, file_set)
        if asset is not None:
            assets.append(asset)
            claimed |= spine_files

    for index, path in enumerate(files):
        if index % PROGRESS_EVERY == 0 and checkpoint is not None:
            checkpoint()
        suffix = path.suffix.lower()
        if suffix not in {".json", ".skel"} or path in claimed:
            continue
        if suffix == ".json" and not _valid_spine_json(path):
            continue
        base = path.stem
        related = {path}
        skel_path = path.parent / f"{base}.skel"
        if skel_path in file_set:
            related.add(skel_path)
        preview_path = path.parent / f"{base}.png"
        if preview_path in file_set:
            related.add(preview_path)
        assets.append(
            DiscoveredAsset(
                kind="spine",
                primary_path=path,
                related_paths=tuple(sorted(related, key=lambda item: item.as_posix())),
                display_name=base,
            )
        )
        claimed |= set(related)

    for index, path in enumerate(files):
        if index % PROGRESS_EVERY == 0 and checkpoint is not None:
            checkpoint()
        if path in claimed:
            continue
        suffix = path.suffix.lower()
        if suffix == ".apng":
            kind: AssetKind = "apng"
        elif suffix in IMAGE_SUFFIXES:
            kind = "image"
        else:
            continue
        assets.append(
            DiscoveredAsset(
                kind=kind,
                primary_path=path,
                related_paths=(),
                display_name=path.stem,
            )
        )

    return sorted(assets, key=lambda asset: asset.primary_path.as_posix())