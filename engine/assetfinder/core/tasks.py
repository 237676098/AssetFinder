"""引擎任务中心：统一任务执行、排队、控制、快照与进度事件。

业务只通过 TaskContext 上报进度和检查暂停/取消，不再各自维护状态或发布进度事件。
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Generic, Sequence, TypeVar

logger = logging.getLogger(__name__)


class TaskState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    PAUSED = "paused"
    CANCELING = "canceling"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELED = "canceled"


ACTIVE_STATES = {
    TaskState.QUEUED,
    TaskState.RUNNING,
    TaskState.PAUSED,
    TaskState.CANCELING,
}
TERMINAL_STATES = {
    TaskState.SUCCEEDED,
    TaskState.FAILED,
    TaskState.CANCELED,
}

ERROR_LIMIT = 2000


class TaskCanceled(Exception):
    """任务被取消；worker 捕获后正常退出。"""


class TaskPaused(Exception):
    """任务已暂停；用于不允许阻塞的流式调用。"""


class TaskNotFound(LookupError):
    pass


class TaskActionUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class TaskSpec:
    kind: str
    worker: Callable[["TaskContext"], None]
    subject_id: str | None = None
    subject_name: str | None = None
    trigger: str = "manual"
    serial_group: str | None = None
    dedupe_key: str | None = None
    can_pause: bool = False
    can_cancel: bool = True


@dataclass
class _Task:
    id: str
    spec: TaskSpec
    state: TaskState
    queued_at: float
    can_pause: bool
    can_cancel: bool
    started_at: float | None = None
    phase: str | None = None
    phase_started_at: float | None = None
    item: str | None = None
    step: str | None = None
    done: int = 0
    total: int | None = None
    failed: int = 0
    error: str | None = None
    finished_at: float | None = None
    cancel_requested: bool = False
    thread: threading.Thread | None = None
    terminal: threading.Event = field(default_factory=threading.Event)
    context: "TaskContext | None" = None


@dataclass
class _SerialGroup:
    active_id: str | None = None
    pending: list[str] = field(default_factory=list)


class TaskContext:
    """业务 worker 的进度与控制接口。"""

    def __init__(self, center: "TaskCenter", task: _Task) -> None:
        self._center = center
        self._task = task

    @property
    def id(self) -> str:
        return self._task.id

    @property
    def kind(self) -> str:
        return self._task.spec.kind

    @property
    def subject_id(self) -> str | None:
        return self._task.spec.subject_id

    @property
    def cancel_requested(self) -> bool:
        with self._center._cond:
            return self._task.cancel_requested

    def enter_stage(
        self,
        phase: str,
        *,
        can_pause: bool | None = None,
        can_cancel: bool | None = None,
    ) -> None:
        with self._center._cond:
            task = self._task
            task.phase = phase
            task.phase_started_at = self._center._clock()
            task.item = None
            task.step = None
            task.done = 0
            task.total = None
            if can_pause is not None:
                task.can_pause = can_pause
            if can_cancel is not None:
                task.can_cancel = can_cancel
            self._center._touch(force=True)

    def set_controls(self, *, can_pause: bool, can_cancel: bool) -> None:
        with self._center._cond:
            self._task.can_pause = can_pause
            self._task.can_cancel = can_cancel
            self._center._touch(force=True)

    def set_progress(self, done: int, total: int | None) -> None:
        with self._center._cond:
            self._task.done = max(0, int(done))
            self._task.total = None if total is None else max(0, int(total))
            self._center._touch(force=False)

    def set_total(self, total: int | None) -> None:
        with self._center._cond:
            self._task.total = None if total is None else max(0, int(total))
            self._center._touch(force=False)

    def advance(self, n: int = 1) -> None:
        with self._center._cond:
            self._task.done += max(0, int(n))
            self._center._touch(force=False)

    def set_item(self, item: str | None) -> None:
        with self._center._cond:
            self._task.item = item
            self._center._touch(force=False)

    def set_step(self, step: str | None) -> None:
        with self._center._cond:
            self._task.step = step
            self._center._touch(force=False)

    def add_failed(self, n: int = 1) -> None:
        with self._center._cond:
            self._task.failed += max(0, int(n))
            self._center._touch(force=False)

    def checkpoint(self) -> None:
        """暂停时阻塞；取消时抛出 TaskCanceled。"""
        with self._center._cond:
            task = self._task
            if task.cancel_requested:
                raise TaskCanceled
            while task.state is TaskState.PAUSED:
                self._center._cond.wait()
                if task.cancel_requested:
                    raise TaskCanceled

    def poll(self) -> None:
        """不阻塞：暂停抛 TaskPaused，取消抛 TaskCanceled。"""
        with self._center._cond:
            task = self._task
            if task.cancel_requested:
                raise TaskCanceled
            if task.state is TaskState.PAUSED:
                raise TaskPaused

    def wait_until_resumed(self) -> None:
        with self._center._cond:
            task = self._task
            while task.state is TaskState.PAUSED and not task.cancel_requested:
                self._center._cond.wait()
            if task.cancel_requested:
                raise TaskCanceled


class TaskCenter:
    """任务注册、执行、串行排队、控制与快照。"""

    def __init__(
        self,
        publish: Callable[[str, dict], None],
        *,
        max_recent: int = 20,
        throttle_seconds: float = 0.25,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._publish = publish
        self._max_recent = max(1, max_recent)
        self._throttle = max(0.0, throttle_seconds)
        self._clock = clock
        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._tasks: dict[str, _Task] = {}
        self._serial: dict[str, _SerialGroup] = {}
        self._recent: deque[dict] = deque()
        self._closed = False
        self._last_publish = 0.0
        self._pending_snapshot: dict | None = None
        self._publish_timer: threading.Timer | None = None

    def submit(self, spec: TaskSpec) -> TaskContext:
        with self._cond:
            if self._closed:
                raise RuntimeError("任务中心已关闭")
            task = self._create(spec)
            if spec.serial_group is None:
                self._start(task)
                return task.context  # type: ignore[return-value]

            group = self._serial.setdefault(spec.serial_group, _SerialGroup())
            if group.active_id is None:
                group.active_id = task.id
                self._start(task)
                return task.context  # type: ignore[return-value]

            if spec.dedupe_key is not None:
                for pending_id in group.pending:
                    pending = self._tasks[pending_id]
                    if pending.spec.dedupe_key == spec.dedupe_key:
                        self._remove_task(task.id)
                        return pending.context  # type: ignore[return-value]

            task.state = TaskState.QUEUED
            group.pending.append(task.id)
            self._touch(force=True)
            return task.context  # type: ignore[return-value]

    def snapshot(self) -> dict:
        with self._cond:
            return self._snapshot()

    def pause(self, task_id: str) -> None:
        with self._cond:
            task = self._require(task_id)
            if task.state is not TaskState.RUNNING or not task.can_pause:
                raise TaskActionUnavailable("当前任务不可暂停")
            task.state = TaskState.PAUSED
            self._cond.notify_all()
            self._touch(force=True)

    def resume(self, task_id: str) -> None:
        with self._cond:
            task = self._require(task_id)
            if task.state is not TaskState.PAUSED:
                raise TaskActionUnavailable("当前任务未暂停")
            task.state = TaskState.RUNNING
            self._cond.notify_all()
            self._touch(force=True)

    def cancel(self, task_id: str) -> None:
        with self._cond:
            task = self._require(task_id)
            self._cancel_locked(task, force=False)
            self._touch(force=True)

    def cancel_subject(self, subject_id: str) -> list[str]:
        with self._cond:
            canceled = [
                task.id
                for task in self._tasks.values()
                if task.state in ACTIVE_STATES and task.spec.subject_id == subject_id
            ]
            for task_id in canceled:
                self._cancel_locked(self._tasks[task_id], force=False)
            self._touch(force=True)
            return canceled

    def wait_until_terminal(self, task_id: str, timeout: float) -> bool:
        with self._cond:
            task = self._tasks.get(task_id)
            if task is None:
                if any(item["id"] == task_id for item in self._recent):
                    return True
                raise TaskNotFound(task_id)
        return task.terminal.wait(max(0.0, timeout))

    def shutdown(self, timeout: float = 10.0) -> None:
        with self._cond:
            self._closed = True
            workers = []
            for task in list(self._tasks.values()):
                if task.state in ACTIVE_STATES:
                    self._cancel_locked(task, force=True)
                    if task.thread is not None:
                        workers.append(task.thread)
            if self._publish_timer is not None:
                self._publish_timer.cancel()
                self._publish_timer = None
            self._pending_snapshot = None
        deadline = self._clock() + timeout
        for thread in workers:
            remaining = deadline - self._clock()
            if remaining <= 0:
                break
            thread.join(remaining)

    # ---- internals ----

    def _create(self, spec: TaskSpec) -> _Task:
        task = _Task(
            id=f"tsk_{uuid.uuid4().hex[:12]}",
            spec=spec,
            state=TaskState.QUEUED,
            queued_at=self._clock(),
            can_pause=spec.can_pause,
            can_cancel=spec.can_cancel,
        )
        task.context = TaskContext(self, task)
        self._tasks[task.id] = task
        return task

    def _remove_task(self, task_id: str) -> None:
        self._tasks.pop(task_id, None)

    def _start(self, task: _Task) -> None:
        task.state = TaskState.RUNNING
        task.started_at = self._clock()
        thread = threading.Thread(target=self._run, args=(task,), daemon=True)
        task.thread = thread
        thread.start()
        self._touch(force=True)

    def _run(self, task: _Task) -> None:
        final = TaskState.SUCCEEDED
        error: str | None = None
        try:
            assert task.context is not None
            task.spec.worker(task.context)
        except TaskCanceled:
            final = TaskState.CANCELED
        except Exception as exc:
            final = TaskState.FAILED
            error = f"{type(exc).__name__}: {exc}"[:ERROR_LIMIT]
            logger.exception("任务失败：%s %s", task.spec.kind, task.id)
        else:
            if task.cancel_requested:
                final = TaskState.CANCELED
        finally:
            with self._cond:
                task.state = final
                task.error = error
                task.finished_at = self._clock()
                task.terminal.set()
                self._recent.append(self._task_dict(task))
                self._trim_recent()
                self._finish_serial(task)
                self._touch(force=True)

    def _finish_serial(self, task: _Task) -> None:
        group_key = task.spec.serial_group
        if group_key is None:
            return
        group = self._serial.get(group_key)
        if group is None or group.active_id != task.id:
            return
        group.active_id = None
        while group.pending:
            next_id = group.pending.pop(0)
            next_task = self._tasks.get(next_id)
            if next_task is None:
                continue
            group.active_id = next_task.id
            self._start(next_task)
            return
        self._serial.pop(group_key, None)

    def _cancel_locked(self, task: _Task, *, force: bool) -> None:
        if task.state in TERMINAL_STATES:
            raise TaskActionUnavailable("任务已结束")
        if task.state is TaskState.CANCELING:
            return
        if not force and not task.can_cancel:
            raise TaskActionUnavailable("当前任务不可取消")
        if task.state is TaskState.QUEUED:
            self._drop_queued(task)
            return
        task.cancel_requested = True
        task.state = TaskState.CANCELING
        self._cond.notify_all()

    def _drop_queued(self, task: _Task) -> None:
        group_key = task.spec.serial_group
        if group_key is not None:
            group = self._serial.get(group_key)
            if group is not None and task.id in group.pending:
                group.pending.remove(task.id)
        task.state = TaskState.CANCELED
        task.finished_at = self._clock()
        task.terminal.set()
        self._recent.append(self._task_dict(task))
        self._trim_recent()

    def _trim_recent(self) -> None:
        while len(self._recent) > self._max_recent:
            expired = self._recent.popleft()
            self._tasks.pop(expired["id"], None)

    def _require(self, task_id: str) -> _Task:
        task = self._tasks.get(task_id)
        if task is None:
            raise TaskNotFound(task_id)
        return task

    def _task_dict(self, task: _Task) -> dict:
        return {
            "id": task.id,
            "kind": task.spec.kind,
            "subject_id": task.spec.subject_id,
            "subject_name": task.spec.subject_name,
            "trigger": task.spec.trigger,
            "state": task.state.value,
            "phase": task.phase,
            "item": task.item,
            "step": task.step,
            "done": task.done,
            "total": task.total,
            "failed": task.failed,
            "error": task.error,
            "queued_at": task.queued_at,
            "started_at": task.started_at,
            "phase_started_at": task.phase_started_at,
            "finished_at": task.finished_at,
            "can_pause": task.can_pause,
            "can_cancel": task.can_cancel,
            "cancel_requested": task.cancel_requested,
        }

    @staticmethod
    def _active_priority(task: _Task) -> tuple[int, float]:
        order = {
            TaskState.RUNNING: 0,
            TaskState.CANCELING: 0,
            TaskState.PAUSED: 1,
            TaskState.QUEUED: 2,
        }
        return order.get(task.state, 9), task.started_at or task.queued_at

    def _snapshot(self) -> dict:
        active = sorted(
            (task for task in self._tasks.values() if task.state in ACTIVE_STATES),
            key=self._active_priority,
        )
        return {
            "active": [self._task_dict(task) for task in active],
            "recent": list(reversed(self._recent)),
        }

    def _touch(self, *, force: bool) -> None:
        if self._closed:
            return
        snapshot = self._snapshot()
        now = self._clock()
        if force or self._throttle == 0 or now - self._last_publish >= self._throttle:
            self._last_publish = now
            self._pending_snapshot = None
            if self._publish_timer is not None:
                self._publish_timer.cancel()
                self._publish_timer = None
            self._publish("activity", snapshot)
            return

        self._pending_snapshot = snapshot
        if self._publish_timer is None:
            delay = max(0.0, self._throttle - (now - self._last_publish))
            timer = threading.Timer(delay, self._flush_pending)
            timer.daemon = True
            self._publish_timer = timer
            timer.start()

    def _flush_pending(self) -> None:
        with self._cond:
            snapshot = self._pending_snapshot
            self._pending_snapshot = None
            self._publish_timer = None
            if snapshot is None or self._closed:
                return
            self._last_publish = self._clock()
        self._publish("activity", snapshot)


T = TypeVar("T")


@dataclass(frozen=True)
class Stage(Generic[T]):
    key: str
    run: Callable[[T, TaskContext], None]


class Pipeline(Generic[T]):
    """线性流水线：按顺序进入 Stage，每段之间检查暂停/取消。"""

    def __init__(self, stages: Sequence[Stage[T]]) -> None:
        self._stages = stages

    def run(self, task: TaskContext, state: T) -> None:
        for stage in self._stages:
            task.checkpoint()
            task.enter_stage(stage.key)
            stage.run(state, task)