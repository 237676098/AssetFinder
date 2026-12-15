from assetfinder.core.workspaces import Workspace
from assetfinder.indexing.watcher import WorkspaceWatcher


class FakeRunner:
    def __init__(self):
        self.calls = []

    def request_scan(self, workspace_id, trigger):
        self.calls.append((workspace_id, trigger))
        return True


def _workspace(tmp_path, enabled=True):
    return Workspace("w", str(tmp_path), "w", enabled, [], 0, None)


def test_burst_events_coalesce_into_one_rescan(tmp_path):
    runner = FakeRunner()
    watcher = WorkspaceWatcher(runner, debounce_ms=50)
    watcher.start([_workspace(tmp_path)])
    try:
        for _ in range(20):
            watcher.enqueue(tmp_path / "a.png")
        watcher.flush_now()
    finally:
        watcher.stop()
    assert runner.calls == [("w", "watcher")]


def test_disabled_workspace_not_watched(tmp_path):
    runner = FakeRunner()
    watcher = WorkspaceWatcher(runner, debounce_ms=50)
    watcher.start([_workspace(tmp_path, enabled=False)])
    try:
        watcher.enqueue(tmp_path / "a.png")
        watcher.flush_now()
    finally:
        watcher.stop()
    assert runner.calls == []