import logging
import threading
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable

from ..config import Settings
from ..search.embedder import Embedder
from .downloader import DownloadPaused, IntegrityError, ModelDownloader
from .manifest import ModelManifest

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelStatus:
    state: str
    downloaded: int = 0
    total: int = 0
    speed: float = 0.0
    error: str | None = None


class ModelManager:
    """管理 CLIP 模型的下载、加载与向量补算。"""

    def __init__(
        self,
        settings: Settings,
        manifest: ModelManifest,
        embedder_factory: Callable[[Path], Embedder],
        publish: Callable[[str, dict], None],
        downloader_factory: Callable[[Callable[[dict], None]], ModelDownloader] | None = None,
    ) -> None:
        self._settings = settings
        self._manifest = manifest
        self._embedder_factory = embedder_factory
        self._publish = publish
        self._downloader_factory = downloader_factory or (
            lambda on_progress: ModelDownloader(
                settings.models_dir, manifest, on_progress
            )
        )
        self._total = sum(item.size for item in manifest.files)
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._pause_event = threading.Event()
        self._embedder: Embedder | None = None
        self._pipeline = None
        self._backfill_started = False
        self._status = ModelStatus(
            state="missing", downloaded=0, total=self._total
        )

    @property
    def manifest(self) -> ModelManifest:
        return self._manifest

    def status(self) -> ModelStatus:
        with self._lock:
            return self._status

    def embedder(self) -> Embedder | None:
        with self._lock:
            embedder = self._embedder
        if embedder is None or not getattr(embedder, "ready", False):
            return None
        return embedder

    def _model_files(self) -> tuple[Path, ...]:
        return tuple(
            self._settings.models_dir / self._manifest.id / item.name
            for item in self._manifest.files
        )

    def _is_installed(self) -> bool:
        for model_file, path in zip(self._manifest.files, self._model_files()):
            if not path.is_file() or path.stat().st_size != model_file.size:
                return False
        return True

    def _set_status(self, **changes) -> ModelStatus:
        with self._lock:
            self._status = replace(self._status, **changes)
            status = self._status
        self._publish(
            "model_state",
            {
                "state": status.state,
                "downloaded": status.downloaded,
                "total": status.total,
                "speed": status.speed,
                "error": status.error,
            },
        )
        return status

    def _on_progress(self, progress: dict) -> None:
        current = progress.get("file")
        prior = 0
        for item in self._manifest.files:
            if item.name == current:
                break
            prior += item.size
        self._set_status(
            downloaded=prior + int(progress.get("downloaded", 0)),
            speed=float(progress.get("speed", 0.0)),
        )

    def _start_loading(self) -> None:
        with self._lock:
            if self._embedder is not None:
                return
            self._set_status(state="loading", error=None)
            thread = threading.Thread(
                target=self._load_worker,
                name="assetfinder-model-load",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def _load_worker(self) -> None:
        try:
            embedder = self._embedder_factory(self._model_files()[0])
            embedder.load()
        except Exception as exc:
            logger.exception("模型加载失败")
            self._set_status(state="error", error=str(exc), speed=0.0)
            return
        with self._lock:
            self._embedder = embedder
        self._set_status(
            state="ready",
            downloaded=self._total,
            speed=0.0,
            error=None,
        )
        self._attach_pipeline()

    def start_if_installed(self) -> None:
        with self._lock:
            if self._embedder is not None:
                return
            if self._thread is not None and self._thread.is_alive():
                return
        if self._is_installed():
            self._start_loading()
        else:
            self._set_status(state="missing", downloaded=0, speed=0.0)

    def start_download(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            if self._embedder is not None and self._is_installed():
                return
            self._pause_event.clear()
            self._set_status(
                state="downloading",
                downloaded=0,
                speed=0.0,
                error=None,
            )
            thread = threading.Thread(
                target=self._download_worker,
                name="assetfinder-model-download",
                daemon=True,
            )
            self._thread = thread
            thread.start()

    def pause(self) -> None:
        with self._lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                return
            self._pause_event.set()
            if self._status.state == "downloading":
                self._set_status(state="paused", speed=0.0)

    def retry(self) -> None:
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5)
        self.start_download()

    def _download_worker(self) -> None:
        try:
            downloader = self._downloader_factory(self._on_progress)
            downloader.download(self._pause_event)
        except DownloadPaused:
            self._set_status(state="paused", speed=0.0)
            return
        except IntegrityError as exc:
            logger.exception("模型文件校验失败")
            self._set_status(state="error", error=str(exc), speed=0.0)
            return
        except Exception as exc:
            logger.exception("模型下载失败")
            self._set_status(state="error", error=str(exc), speed=0.0)
            return
        self._start_loading()

    def attach_pipeline(self, pipeline) -> None:
        with self._lock:
            self._pipeline = pipeline
            embedder = self._embedder
        if embedder is not None:
            self._attach_pipeline()

    def _attach_pipeline(self) -> None:
        with self._lock:
            pipeline = self._pipeline
            embedder = self._embedder
            if pipeline is None or embedder is None or self._backfill_started:
                return
            self._backfill_started = True
        pipeline.set_embedder(embedder)
        thread = threading.Thread(
            target=pipeline.backfill_embeddings,
            name="assetfinder-model-backfill",
            daemon=True,
        )
        thread.start()