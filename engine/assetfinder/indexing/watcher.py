import logging
import threading
from pathlib import Path
from typing import Sequence

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from ..core.workspaces import Workspace
from .runner import IndexRunner

logger = logging.getLogger(__name__)


class _Handler(FileSystemEventHandler):
    def __init__(self, watcher: "WorkspaceWatcher") -> None:
        self._watcher = watcher

    def on_any_event(self, event) -> None:
        if event.event_type in {"opened", "closed_no_write"}:
            return
        source = getattr(event, "src_path", None)
        if source:
            self._watcher.enqueue(Path(source))


class WorkspaceWatcher:
    def __init__(self, runner: IndexRunner, debounce_ms: int = 500) -> None:
        self._runner = runner
        self._debounce = debounce_ms / 1000.0
        self._lock = threading.Lock()
        self._observer: Observer | None = None
        self._roots: list[tuple[Path, str]] = []
        self._pending: set[str] = set()
        self._timer: threading.Timer | None = None

    def start(self, workspaces: Sequence[Workspace]) -> None:
        self.stop()
        roots = [
            (Path(workspace.path).resolve(), workspace.id)
            for workspace in workspaces
            if workspace.enabled
        ]
        if not roots:
            return
        observer = Observer()
        for root, _ in roots:
            try:
                observer.schedule(_Handler(self), str(root), recursive=True)
            except OSError:
                logger.exception("无法监听目录：%s", root)
        observer.daemon = True
        observer.start()
        with self._lock:
            self._observer = observer
            self._roots = roots

    def update(self, workspaces: Sequence[Workspace]) -> None:
        self.start(workspaces)

    def stop(self) -> None:
        with self._lock:
            observer = self._observer
            timer = self._timer
            self._observer = None
            self._timer = None
            self._roots = []
            self._pending.clear()
        if timer is not None:
            timer.cancel()
        if observer is not None:
            observer.stop()
            observer.join(timeout=2)

    def enqueue(self, path: Path) -> None:
        resolved = Path(path).resolve()
        with self._lock:
            workspace_id = next(
                (wid for root, wid in self._roots if resolved.is_relative_to(root)),
                None,
            )
            if workspace_id is None:
                return
            self._pending.add(workspace_id)
            if self._timer is not None:
                self._timer.cancel()
            timer = threading.Timer(self._debounce, self._flush)
            timer.daemon = True
            self._timer = timer
            timer.start()

    def _flush(self) -> None:
        with self._lock:
            workspace_ids = list(self._pending)
            self._pending.clear()
            self._timer = None
        for workspace_id in workspace_ids:
            self._runner.request_scan(workspace_id)

    def flush_now(self) -> None:
        with self._lock:
            timer = self._timer
            self._timer = None
        if timer is not None:
            timer.cancel()
        self._flush()