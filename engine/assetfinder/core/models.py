from dataclasses import dataclass


@dataclass(frozen=True)
class FileStat:
    path: str
    size: int
    mtime: float