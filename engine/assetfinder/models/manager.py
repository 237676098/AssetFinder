import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import Settings
from ..core.tasks import (
    Pipeline,
    Stage,
    TaskCanceled,
    TaskCenter,
    TaskContext,
    TaskSpec,
)
from ..search.embedder import Embedder
from .downloader import ModelDownloader
from .manifest import ModelManifest

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ModelStatus:
    state: str
    error: str | None = None


class ModelManager:
    """管理 CLIP 模型的准备任务与就绪状态。"""

    def __init__(
        self,
        settings: Settings,
        manifest: ModelManifest,
        embedder_factory: Callable[[Path], Embedder],
        tasks: TaskCenter,
        on_ready: Callable[[Embedder], None],
        downloader_factory: Callable[[Path, ModelManifest], ModelDownloader] | None = None,
    ) -> None:
        self._settings = settings
        self._manifest = manifest
        self._embedder_factory = embedder_factory
        self._tasks = tasks
        self._on_ready = on_ready
        self._downloader_factory = downloader_factory or ModelDownloader
        self._total = sum(item.size for item in manifest.files)
        self._lock = threading.RLock()
        self._embedder: Embedder | None = None
        self._status = ModelStatus(state="missing")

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

    def _set_state(self, state: str, error: str | None = None) -> None:
        with self._lock:
            self._status = ModelStatus(state=state, error=error)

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

    def prepare(
        self, *, trigger: str = "manual", force_download: bool = False
    ) -> TaskContext | None:
        with self._lock:
            if self._embedder is not None and self._is_installed():
                return None

        stages = []
        if force_download or not self._is_installed():
            stages.append(Stage("download", self._download_stage))
        stages.append(Stage("load", self._load_stage))

        return self._tasks.submit(
            TaskSpec(
                kind="model_prepare",
                subject_id=self._manifest.id,
                subject_name=self._manifest.name,
                trigger=trigger,
                serial_group="model_prepare",
                dedupe_key=self._manifest.id,
                can_pause=True,
                can_cancel=True,
                worker=lambda task: Pipeline(stages).run(task, None),
            )
        )

    def start_if_installed(self, trigger: str = "startup") -> TaskContext | None:
        if self._embedder is not None:
            return None
        if self._is_installed():
            return self.prepare(trigger=trigger)
        self._set_state("missing")
        return None

    def _download_stage(self, _state, task: TaskContext) -> None:
        task.set_controls(can_pause=True, can_cancel=True)
        task.set_total(self._total)

        if self._is_installed():
            task.set_progress(self._total, self._total)
            return

        offsets = []
        prior = 0
        for item in self._manifest.files:
            offsets.append(prior)
            prior += item.size

        def on_progress(index: int, downloaded: int) -> None:
            task.set_progress(offsets[index] + downloaded, self._total)

        downloader = self._downloader_factory(self._settings.models_dir, self._manifest)
        try:
            downloader.download(task, on_progress)
        except TaskCanceled:
            raise
        except Exception as exc:
            logger.exception("模型下载失败")
            self._set_state("error", error=str(exc))
            raise
        task.set_progress(self._total, self._total)

    def _load_stage(self, _state, task: TaskContext) -> None:
        task.set_controls(can_pause=False, can_cancel=False)
        self._set_state("loading")
        try:
            embedder = self._embedder_factory(self._model_files()[0])
            embedder.load()
        except Exception as exc:
            logger.exception("模型加载失败")
            self._set_state("error", error=str(exc))
            raise

        with self._lock:
            self._embedder = embedder
        self._set_state("ready")
        self._on_ready(embedder)