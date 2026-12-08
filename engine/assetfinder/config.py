import os
from dataclasses import dataclass
from pathlib import Path

from . import __version__


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    lance_dir: Path
    thumbnails_dir: Path
    previews_dir: Path
    renders_dir: Path
    models_dir: Path
    tmp_dir: Path
    logs_dir: Path
    token: str
    port: int
    spine_render_service: Path
    vlm_runtime_dir: Path
    version: str = __version__


def load_settings() -> Settings:
    raw_data_dir = os.environ.get("ASSETFINDER_DATA_DIR")
    data_dir = Path(raw_data_dir).expanduser() if raw_data_dir else Path.home() / "AssetFinder"
    data_dir = data_dir.resolve()

    settings = Settings(
        data_dir=data_dir,
        db_path=data_dir / "assetfinder.db",
        lance_dir=data_dir / "lance",
        thumbnails_dir=data_dir / "thumbnails",
        previews_dir=data_dir / "previews",
        renders_dir=data_dir / "renders",
        models_dir=data_dir / "models",
        tmp_dir=data_dir / "tmp",
        logs_dir=data_dir / "logs",
        token=os.environ.get("ASSETFINDER_TOKEN", ""),
        port=int(os.environ.get("ASSETFINDER_PORT", "0") or "0"),
        spine_render_service=Path(
            os.environ.get(
                "ASSETFINDER_SPINE_RENDER_SERVICE",
                str(Path(__file__).resolve().parents[2] / "services" / "spine-render"),
            )
        ),
        vlm_runtime_dir=Path(
            os.environ.get(
                "ASSETFINDER_VLM_RUNTIME_DIR",
                str(Path(__file__).resolve().parents[2] / "build" / "vlm-download" / "llama"),
            )
        ),
    )
    for directory in (
        settings.data_dir,
        settings.lance_dir,
        settings.thumbnails_dir,
        settings.previews_dir,
        settings.renders_dir,
        settings.models_dir,
        settings.tmp_dir,
        settings.logs_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    return settings