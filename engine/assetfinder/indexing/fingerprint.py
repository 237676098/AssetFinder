import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import xxhash

from .scanner import DiscoveredAsset


@dataclass(frozen=True)
class FileStat:
    path: str
    size: int
    mtime: float


def file_stats(asset: DiscoveredAsset) -> list[FileStat]:
    paths = {asset.primary_path, *asset.related_paths}
    stats = []
    for path in sorted(paths, key=lambda item: item.as_posix()):
        info = path.stat()
        stats.append(FileStat(path=str(path), size=info.st_size, mtime=info.st_mtime))
    return stats


def _hash_file(path: str) -> str:
    hasher = xxhash.xxh64()
    with Path(path).open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def fingerprint_files(stats: Sequence[FileStat]) -> str:
    digest = hashlib.sha256()
    for stat in sorted(stats, key=lambda item: item.path):
        digest.update(
            f"{stat.path}\0{stat.size}\0{stat.mtime:.6f}\0{_hash_file(stat.path)}\n".encode()
        )
    return digest.hexdigest()


def asset_id(workspace_id: str, primary_path: Path) -> str:
    resolved = str(Path(primary_path).resolve())
    return hashlib.sha1(f"{workspace_id}\0{resolved}".encode()).hexdigest()