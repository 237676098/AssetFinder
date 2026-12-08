import json
import os
from pathlib import Path
from typing import Iterator


def cocos_skeleton_uuid(primary_path: Path) -> str | None:
    if primary_path.suffix.lower() != ".json":
        return None
    meta_path = Path(f"{primary_path}.meta")
    if not meta_path.is_file():
        return None
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    uuid = data.get("uuid")
    return str(uuid) if uuid else None


def _prefab_files(root: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            name
            for name in dirnames
            if not name.startswith(".") and name not in {"node_modules", "__pycache__"}
        ]
        for name in filenames:
            if name.lower().endswith(".prefab"):
                yield Path(dirpath) / name


def prefab_premultiplied_alpha(root: Path) -> dict[str, bool]:
    """Map Cocos skeleton UUID to the prefab's premultipliedAlpha setting."""
    flags: dict[str, set[bool]] = {}
    for path in _prefab_files(Path(root)):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, list):
            continue
        for node in data:
            if not isinstance(node, dict):
                continue
            kind = str(node.get("__type__", ""))
            if "Skeleton" not in kind and "Spine" not in kind:
                continue
            skeleton = node.get("_N$skeletonData")
            uuid = skeleton.get("__uuid__") if isinstance(skeleton, dict) else None
            flag = node.get("premultipliedAlpha")
            if uuid and isinstance(flag, bool):
                flags.setdefault(str(uuid), set()).add(flag)
    return {
        uuid: next(iter(values))
        for uuid, values in flags.items()
        if len(values) == 1
    }