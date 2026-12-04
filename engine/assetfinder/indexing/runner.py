import logging
import threading

from .pipeline import IndexPipeline, IndexStatus

logger = logging.getLogger(__name__)


class IndexRunner:
    def __init__(self, pipeline: IndexPipeline) -> None:
        self._pipeline = pipeline
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._current: str | None = None
        self._pending: set[str] = set()

    def request_scan(self, workspace_id: str) -> bool:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                self._pending.add(workspace_id)
                return False
            self._current = workspace_id
            self._thread = threading.Thread(
                target=self._run,
                name="assetfinder-indexer",
                daemon=True,
            )
            self._thread.start()
            return True

    def _run(self) -> None:
        while True:
            with self._lock:
                workspace_id = self._current
            try:
                self._pipeline.scan_workspace(workspace_id)
            except Exception:
                logger.exception("索引任务失败：%s", workspace_id)

            with self._lock:
                if self._pending:
                    self._current = self._pending.pop()
                    continue
                if self._thread is threading.current_thread():
                    self._thread = None
                    self._current = None
                return

    def status(self) -> IndexStatus:
        return self._pipeline.status()

    def pause(self) -> None:
        self._pipeline.pause()

    def resume(self) -> None:
        self._pipeline.resume()

    def shutdown(self) -> None:
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(timeout=30)