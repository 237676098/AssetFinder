from dataclasses import dataclass
from pathlib import Path
import json


@dataclass(frozen=True)
class ModelFile:
    name: str
    size: int
    sha256: str
    urls: tuple[str, ...]


@dataclass(frozen=True)
class ModelManifest:
    id: str
    name: str
    version: str
    files: tuple[ModelFile, ...]


def read_manifest(path: Path) -> ModelManifest:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return ModelManifest(
        id=str(data["id"]),
        name=str(data["name"]),
        version=str(data["version"]),
        files=tuple(
            ModelFile(
                name=str(item["name"]),
                size=int(item["size"]),
                sha256=str(item["sha256"]),
                urls=tuple(str(url) for url in item["urls"]),
            )
            for item in data["files"]
        ),
    )


def load_manifest() -> ModelManifest:
    return read_manifest(Path(__file__).with_name("model_manifest.json"))