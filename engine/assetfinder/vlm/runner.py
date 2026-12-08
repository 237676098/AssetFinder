import logging
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable

from ..config import Settings
from ..core.assets_store import (
    count_vlm_candidates,
    list_vlm_candidates,
    set_asset_vlm,
)
from ..core.db import Database
from ..core.lancedb_store import VectorRow
from ..search.embedder import Embedder
from .annotator import VLM_VERSION, annotate, merge_annotation
from .manager import VlmManager

logger = logging.getLogger(__name__)

CAPTION_BUFFER_SIZE = 64


@dataclass(frozen=True)
class VlmProgress:
    running: bool = False
    paused: bool = False
    done: int = 0
    total: int = 0
    error: str | None = None


class VlmRunner:
    def __init__(
        self,
        database: Database,
        settings: Settings,
        manager: VlmManager,
        publish: Callable[[str, dict], None],
        caption_vectors=None,
        embedder: Callable[[], Embedder | None] | None = None,
    ) -> None:
        self._db = database
        self._settings = settings
        self._manager = manager
        self._publish = publish
        self._caption_vectors = caption_vectors
        self._embedder = embedder or (lambda: None)
        self._thread: threading.Thread | None = None
        self._pause = threading.Event()
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self._progress = VlmProgress()
        self._caption_buffer: list[VectorRow] = []

    def status(self) -> VlmProgress:
        with self._lock:
            return self._progress

    def _set_progress(self, **changes) -> VlmProgress:
        with self._lock:
            self._progress = replace(self._progress, **changes)
            progress = self._progress
        self._publish(
            "vlm_progress",
            {
                "running": progress.running,
                "paused": progress.paused,
                "done": progress.done,
                "total": progress.total,
                "error": progress.error,
            },
        )
        return progress

    def start(self, workspace_id: str | None = None, limit: int = 2000) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            candidates = list_vlm_candidates(
                self._db, VLM_VERSION, workspace_id=workspace_id, limit=limit
            )
            if not candidates:
                self._set_progress(running=False, paused=False, total=0, error=None)
                return
            total = min(
                count_vlm_candidates(self._db, VLM_VERSION, workspace_id),
                limit,
            )
            self._pause.clear()
            self._stop.clear()
            self._set_progress(
                running=True, paused=False, done=0, total=total, error=None
            )
            self._thread = threading.Thread(
                target=self._worker,
                args=(workspace_id, limit),
                name="assetfinder-vlm-annotate",
                daemon=True,
            )
            self._thread.start()

    def pause(self) -> None:
        self._pause.set()
        self._set_progress(paused=True)

    def resume(self) -> None:
        self._pause.clear()
        self._set_progress(paused=False)

    def stop(self) -> None:
        self._stop.set()
        self._pause.set()
        self._set_progress(paused=False, running=False)

    def _worker(self, workspace_id: str | None, limit: int) -> None:
        skipped: set[str] = set()
        done = 0
        try:
            base_url = self._manager.wait_until_ready()
            api_key = self._manager.api_key()
        except Exception as exc:
            logger.exception("VLM 启动失败")
            self._set_progress(running=False, error=str(exc))
            return
        try:
            while not self._stop.is_set() and done < limit:
                candidates = list_vlm_candidates(
                    self._db, VLM_VERSION, workspace_id=workspace_id, limit=200
                )
                candidates = [item for item in candidates if item.id not in skipped]
                if not candidates:
                    break
                for record in candidates:
                    if self._stop.is_set():
                        break
                    while self._pause.is_set() and not self._stop.is_set():
                        time.sleep(0.2)
                    if self._stop.is_set():
                        break
                    try:
                        annotation, caption = annotate(
                            base_url, api_key, record, self._settings
                        )
                        meta = merge_annotation(record.meta, annotation)
                        set_asset_vlm(
                            self._db,
                            record.id,
                            meta,
                            caption,
                            VLM_VERSION,
                            annotation["confidence"],
                        )
                        self._index_caption(record, caption)
                        done += 1
                        self._set_progress(done=done)
                        if done >= limit:
                            break
                    except Exception:
                        logger.exception("VLM 标注失败：%s", record.primary_path)
                        skipped.add(record.id)
                        self._set_progress(error=f"标注失败：{record.display_name}")
            self._set_progress(running=False, paused=False)
        except Exception as exc:
            logger.exception("VLM 标注任务中止")
            self._set_progress(running=False, paused=False, error=str(exc))
        finally:
            self._flush_captions()

    def _flush_captions(self) -> None:
        if self._caption_vectors is None or not self._caption_buffer:
            return
        rows, self._caption_buffer = self._caption_buffer, []
        try:
            self._caption_vectors.upsert(rows)
        except Exception:
            logger.exception("VLM caption 向量批量写入失败：%s 条", len(rows))

    def _index_caption(self, record, caption: str) -> None:
        if self._caption_vectors is None or not caption:
            return
        embedder = self._embedder()
        if embedder is None or not getattr(embedder, "ready", False):
            return
        try:
            vector = embedder.encode_text(caption)
            self._caption_buffer.append(
                VectorRow(
                    asset_id=record.id,
                    workspace_id=record.workspace_id,
                    kind=record.kind,
                    status=record.status,
                    vector=vector,
                )
            )
            if len(self._caption_buffer) >= CAPTION_BUFFER_SIZE:
                self._flush_captions()
        except Exception:
            logger.exception("VLM caption 向量化失败：%s", record.primary_path)