# 引擎任务与活动中心 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在引擎中建立统一的 Task/Pipeline 执行与上报模型，并让桌面端常驻展示“引擎当前在做什么、进度、阶段、失败与控制”。

**Architecture:** `TaskCenter` 负责任务执行、串行排队、控制、快照与 SSE；`TaskContext` 是业务唯一的进度/控制入口；索引、模型准备/回填、VLM 准备/标注改写成线性 `Pipeline`。前端只保留一条 SSE，通过 Header 常驻入口 + 活动抽屉 + 底部摘要展示全部任务。

**Tech Stack:** Python 3.11 / FastAPI / threading / SSE；Electron + React 18 + Ant Design + TypeScript / vitest。

**Spec:** `docs/superpowers/specs/2026-12-15-engine-task-activity-design.md`

## Global Constraints

- 不引入新依赖；任务只在引擎进程内存在，不持久化。
- 后端只发稳定的 `kind/phase/step/trigger` key 与原始错误；界面中文文案统一在前端映射。
- 所有时间字段使用 epoch 秒（float），与现有 workspace 时间戳一致。
- 任务中心最多保留 20 条终态记录；进度事件节流 250ms，状态/阶段/终态立即推送。
- 保留现有行为：启动自动扫描、watchdog 增量、模型下载/校验/加载、VLM 运行时常驻、MCP 只读。
- 旧状态/控制接口与旧进度事件必须删除，桌面端与引擎同版本发布。
- 提交（commit）不在本计划内执行；用户要求时再提交/推送。

## Review Focus

- 取消请求在 worker 正常返回之后到达：终态必须是 `canceled`，不能显示成功。
- 串行组里 active 任务暂停、后面有排队任务：排队任务保持 queued，恢复/取消后调度正确。
- 下载在流中途暂停：必须关闭流、保留 `.part`、恢复后用 Range 续传，不能挂住连接。
- 删除正在扫描的素材库：任务取消、无 FK 错误、无孤儿资产行。
- 活动快照在 `total=null`、`phase=null`、`started_at=null` 等空值下，前端标签/ETA 不崩溃。

---

### Task 1: TaskCenter 生命周期与快照

**Files:**
- Create: `engine/assetfinder/core/tasks.py`
- Test: `engine/tests/test_tasks.py`

**Interfaces:**
- Produces:
  - `TaskSpec(kind: str, worker: Callable[[TaskContext], None], subject_id: str | None = None, subject_name: str | None = None, trigger: str = "manual", serial_group: str | None = None, dedupe_key: str | None = None, can_pause: bool = False, can_cancel: bool = True)`
  - `TaskState`（str Enum）：`queued/running/paused/canceling/succeeded/failed/canceled`
  - `TaskContext.id: str`；`enter_stage(phase: str, *, can_pause: bool | None = None, can_cancel: bool | None = None)`；`set_progress(done: int, total: int | None)`；`advance(n: int = 1)`；`set_total(total: int | None)`；`set_item(item: str | None)`；`set_step(step: str | None)`；`add_failed(n: int = 1)`；`set_controls(*, can_pause: bool, can_cancel: bool)`
  - `TaskCenter(publish: Callable[[str, dict], None], *, max_recent: int = 20, throttle_seconds: float = 0.25, clock: Callable[[], float] = time.time)`
  - `TaskCenter.submit(spec) -> TaskContext`
  - `TaskCenter.snapshot() -> dict`，形状 `{"active": [task_dict...], "recent": [task_dict...]}`
  - `TaskCenter.wait_until_terminal(task_id: str, timeout: float) -> bool`
  - `TaskCenter.shutdown(timeout: float = 10.0) -> None`

- [ ] **Step 1: 写失败测试**

```python
# engine/tests/test_tasks.py
import threading

from assetfinder.core.tasks import TaskCenter, TaskSpec


def test_task_runs_and_moves_to_recent():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    started = threading.Event()

    def worker(task):
        task.enter_stage("process")
        task.set_total(3)
        task.set_item("a")
        task.advance()
        started.set()

    ctx = center.submit(TaskSpec(kind="index_scan", worker=worker))
    started.wait(2)
    assert center.wait_until_terminal(ctx.id, 2)
    snap = center.snapshot()
    assert snap["active"] == []
    assert snap["recent"][0]["state"] == "succeeded"
    assert snap["recent"][0]["done"] == 1
    assert snap["recent"][0]["total"] == 3
    center.shutdown()


def test_failure_records_error_and_keeps_recent():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)

    def worker(task):
        raise ValueError("boom")

    ctx = center.submit(TaskSpec(kind="model_prepare", worker=worker))
    assert center.wait_until_terminal(ctx.id, 2)
    task = center.snapshot()["recent"][0]
    assert task["state"] == "failed"
    assert "boom" in task["error"]
    center.shutdown()


def test_recent_is_bounded():
    center = TaskCenter(lambda *_: None, max_recent=3, throttle_seconds=0)
    ids = [
        center.submit(TaskSpec(kind="embedding_backfill", worker=lambda task: None)).id
        for _ in range(5)
    ]
    for task_id in ids:
        assert center.wait_until_terminal(task_id, 2)
    assert len(center.snapshot()["recent"]) == 3
    center.shutdown()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_tasks.py -q`
Expected: FAIL，`assetfinder.core.tasks` 不存在。

- [ ] **Step 3: 实现 `core/tasks.py` 的生命周期与快照**

实现要点：
- 单个 `threading.RLock` 保护所有任务记录、串行组与最近记录。
- 每个任务一个 daemon 线程；worker 异常 → `failed`，正常返回 → `succeeded`。
- `TaskContext` 的更新方法在锁内改记录并调用 `_touch(force=False)`；`enter_stage`/终态调用 `_touch(force=True)`。
- `snapshot()` 生成普通 dict（`state` 用字符串），时间字段用 epoch float；`error` 截断 2000 字符。
- `recent` 用 `collections.deque(maxlen=max_recent)`，按结束时间倒序。
- 本任务先实现 `queued→running` 的单任务路径；串行组留到 Task 2（`serial_group` 字段先存但暂不排队）。
- 节流可先直接用 `throttle_seconds` 判断并立即发布；定时补发在 Task 2 完整实现。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_tasks.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_tasks.py engine/tests/test_events.py -q`
Expected: PASS。不提交。

---

### Task 2: 控制、阶段能力、串行排队与事件节流

**Files:**
- Modify: `engine/assetfinder/core/tasks.py`
- Test: `engine/tests/test_tasks.py`

**Interfaces:**
- Produces:
  - `TaskCanceled`, `TaskPaused`, `TaskNotFound`, `TaskActionUnavailable`
  - `TaskContext.checkpoint() -> None`：暂停阻塞、取消抛 `TaskCanceled`
  - `TaskContext.poll() -> None`：暂停抛 `TaskPaused`、取消抛 `TaskCanceled`
  - `TaskContext.wait_until_resumed() -> None`
  - `TaskCenter.pause(task_id)` / `resume(task_id)` / `cancel(task_id)`
  - `TaskCenter.cancel_subject(subject_id: str) -> list[str]`
  - `TaskContext.cancel_requested: bool`

- [ ] **Step 1: 写失败测试**

```python
def test_pause_blocks_checkpoint_and_resume_releases():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    done = threading.Event()

    def worker(task):
        task.checkpoint()
        done.set()

    ctx = center.submit(TaskSpec(kind="index_scan", worker=worker, can_pause=True))
    center.pause(ctx.id)
    assert not done.wait(0.1)
    assert center.snapshot()["active"][0]["state"] == "paused"
    center.resume(ctx.id)
    assert done.wait(2)
    center.shutdown()


def test_poll_raises_paused_then_canceled():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    seen = []
    ready = threading.Event()
    go = threading.Event()
    after_poll = threading.Event()

    def worker(task):
        ready.set()
        go.wait(2)
        try:
            task.poll()
        except TaskPaused:
            seen.append("paused")
        after_poll.set()
        try:
            task.wait_until_resumed()
            task.poll()
        except TaskCanceled:
            seen.append("canceled")

    ctx = center.submit(TaskSpec(kind="model_prepare", worker=worker, can_pause=True))
    ready.wait(2)
    center.pause(ctx.id)
    go.set()
    assert after_poll.wait(2)
    center.cancel(ctx.id)
    assert center.wait_until_terminal(ctx.id, 2)
    assert seen == ["paused", "canceled"]
    center.shutdown()


def test_unsupported_action_is_rejected():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    ready = threading.Event()
    release = threading.Event()

    def worker(task):
        task.enter_stage("load", can_pause=False, can_cancel=False)
        ready.set()
        release.wait(2)

    ctx = center.submit(TaskSpec(kind="model_prepare", worker=worker, can_pause=True))
    ready.wait(2)
    with pytest.raises(TaskActionUnavailable):
        center.pause(ctx.id)
    with pytest.raises(TaskActionUnavailable):
        center.cancel(ctx.id)
    release.set()
    assert center.wait_until_terminal(ctx.id, 2)
    center.shutdown()


def test_cancel_after_worker_returns_marks_canceled():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    ready = threading.Event()
    release = threading.Event()

    def worker(task):
        ready.set()
        release.wait(2)  # 忽略取消，模拟不可中断调用

    ctx = center.submit(TaskSpec(kind="model_prepare", worker=worker, can_cancel=True))
    ready.wait(2)
    center.cancel(ctx.id)
    assert center.snapshot()["active"][0]["state"] == "canceling"
    release.set()
    assert center.wait_until_terminal(ctx.id, 2)
    assert center.snapshot()["recent"][0]["state"] == "canceled"
    center.shutdown()


def test_serial_group_queues_and_runs_next():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    release = threading.Event()
    order = []

    def first(task):
        release.wait(2)
        order.append("first")

    def second(task):
        order.append("second")

    a = center.submit(TaskSpec(kind="index_scan", worker=first, serial_group="index", dedupe_key="w"))
    b = center.submit(TaskSpec(kind="index_scan", worker=second, serial_group="index", dedupe_key="w2"))
    assert center.snapshot()["active"][1]["state"] == "queued"
    release.set()
    assert center.wait_until_terminal(a.id, 2)
    assert center.wait_until_terminal(b.id, 2)
    assert order == ["first", "second"]
    center.shutdown()


def test_queued_task_stays_queued_while_active_paused():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    go = threading.Event()

    def active(task):
        task.checkpoint()
        go.set()

    a = center.submit(TaskSpec(kind="index_scan", worker=active, serial_group="index", can_pause=True))
    b = center.submit(TaskSpec(kind="index_scan", worker=lambda t: None, serial_group="index"))
    center.pause(a.id)
    assert center.snapshot()["active"][1]["state"] == "queued"
    center.resume(a.id)
    go.wait(2)
    assert center.wait_until_terminal(a.id, 2)
    assert center.wait_until_terminal(b.id, 2)
    center.shutdown()


def test_queued_duplicate_is_coalesced():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    release = threading.Event()

    def first(task):
        release.wait(2)

    a = center.submit(TaskSpec(kind="index_scan", worker=first, serial_group="index", dedupe_key="w"))
    b = center.submit(TaskSpec(kind="index_scan", worker=lambda t: None, serial_group="index", dedupe_key="w"))
    c = center.submit(TaskSpec(kind="index_scan", worker=lambda t: None, serial_group="index", dedupe_key="w"))
    assert b.id == c.id
    assert len([t for t in center.snapshot()["active"] if t["state"] == "queued"]) == 1
    release.set()
    center.wait_until_terminal(a.id, 2)
    center.shutdown()


def test_cancel_subject_cancels_active_and_queued():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)

    def active(task):
        task.checkpoint()

    a = center.submit(TaskSpec(kind="index_scan", worker=active, subject_id="w", serial_group="index", can_cancel=True))
    b = center.submit(TaskSpec(kind="index_scan", worker=lambda t: None, subject_id="w", serial_group="index", can_cancel=True))
    canceled = center.cancel_subject("w")
    assert set(canceled) == {a.id, b.id}
    assert center.wait_until_terminal(a.id, 2)
    assert center.wait_until_terminal(b.id, 2)
    center.shutdown()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_tasks.py -q`
Expected: FAIL，控制/排队相关符号不存在。

- [ ] **Step 3: 实现控制与串行组**

实现要点：
- 用同一个 `threading.Condition(lock)`；`checkpoint()` 在取消时抛 `TaskCanceled`，暂停时 `wait()`；`poll()` 立即抛；`wait_until_resumed()` 只等暂停。
- `pause`：仅 `running && can_pause`；置 `paused`，`notify_all`。
- `resume`：仅 `paused`；置 `running`，`notify_all`。
- `cancel`：`queued` 直接 `canceled` 并从串行队列移除；`running/paused` 置 `canceling`、`cancel_requested=True`、`notify_all`；对 `canceling/终态` 幂等返回。
- worker 返回时若 `cancel_requested` 为真，终态记为 `canceled`；捕获 `TaskCanceled` 记 `canceled`。
- 串行组：`_serial: dict[str, _SerialGroup(active_id, pending: list[_Task])]`；完成后在同一锁内启动下一个。
- 节流：`_touch(force)` 在 ≥250ms 或 force 时发布；否则保存最新快照并在剩余时间到点时由 `threading.Timer` 补发；终态强制 flush。
- `cancel_subject` 遍历非终态任务匹配 `subject_id`，分别 cancel；返回 id 列表。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_tasks.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_tasks.py -q`
Expected: PASS。

---

### Task 3: Pipeline / Stage

**Files:**
- Modify: `engine/assetfinder/core/tasks.py`
- Test: `engine/tests/test_tasks.py`

**Interfaces:**
- Produces:
  - `Stage(key: str, run: Callable[[T, TaskContext], None])`
  - `Pipeline(stages: Sequence[Stage[T]]).run(task: TaskContext, state: T) -> None`

- [ ] **Step 1: 写失败测试**

```python
def test_pipeline_enters_stages_in_order_and_reports_phase():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    visited = []

    def stage_a(state, task):
        visited.append("a")
        state.append(1)

    def stage_b(state, task):
        visited.append("b")
        task.set_progress(1, 2)

    ctx = center.submit(
        TaskSpec(
            kind="index_scan",
            worker=lambda task: Pipeline([
                Stage("discover", stage_a),
                Stage("process", stage_b),
            ]).run(task, []),
        )
    )
    assert center.wait_until_terminal(ctx.id, 2)
    assert visited == ["a", "b"]
    task = center.snapshot()["recent"][0]
    assert task["phase"] == "process"
    assert task["done"] == 1 and task["total"] == 2
    center.shutdown()


def test_pipeline_can_be_canceled_between_stages():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    first_done = threading.Event()

    def first(state, task):
        first_done.set()
        center.cancel(task.id)

    ctx = center.submit(
        TaskSpec(
            kind="index_scan",
            worker=lambda task: Pipeline([Stage("discover", first), Stage("process", lambda s, t: (_ for _ in ()).throw(AssertionError()))]).run(task, []),
            can_cancel=True,
        )
    )
    assert center.wait_until_terminal(ctx.id, 2)
    assert center.snapshot()["recent"][0]["state"] == "canceled"
    center.shutdown()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_tasks.py -q`
Expected: FAIL，`Pipeline/Stage` 不存在。

- [ ] **Step 3: 实现泛型 Pipeline**

```python
T = TypeVar("T")

@dataclass(frozen=True)
class Stage(Generic[T]):
    key: str
    run: Callable[[T, TaskContext], None]

class Pipeline(Generic[T]):
    def __init__(self, stages: Sequence[Stage[T]]) -> None:
        self._stages = stages

    def run(self, task: TaskContext, state: T) -> None:
        for stage in self._stages:
            task.checkpoint()
            task.enter_stage(stage.key)
            stage.run(state, task)
```

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_tasks.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_tasks.py -q`
Expected: PASS。

---

### Task 4: Activity API 与引擎接线

**Files:**
- Create: `engine/assetfinder/api/activity.py`
- Modify: `engine/assetfinder/app.py`
- Test: `engine/tests/test_activity_api.py`

**Interfaces:**
- Consumes: TaskCenter 的 `snapshot/pause/resume/cancel`。
- Produces:
  - `GET /api/activity` → `{"active": [...], "recent": [...]}`
  - `POST /api/activity/{task_id}/pause|resume|cancel` → `{"ok": true}`；未知 404；不可用动作 409
  - `app.state.tasks: TaskCenter`

- [ ] **Step 1: 写失败测试**

```python
def test_activity_snapshot_and_controls(settings):
    app = create_app(settings)
    release = threading.Event()

    def worker(task):
        task.enter_stage("process")
        task.set_total(10)
        task.set_progress(3, 10)
        task.checkpoint()
        release.wait(2)

    ctx = app.state.tasks.submit(
        TaskSpec(kind="index_scan", subject_name="样例", trigger="manual", worker=worker, can_pause=True)
    )
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}

    snap = client.get("/api/activity", headers=headers).json()
    assert snap["active"][0]["id"] == ctx.id
    assert snap["active"][0]["phase"] == "process"
    assert snap["active"][0]["done"] == 3

    assert client.post(f"/api/activity/{ctx.id}/pause", headers=headers).status_code == 200
    assert client.post(f"/api/activity/{ctx.id}/resume", headers=headers).status_code == 200
    assert client.post(f"/api/activity/{ctx.id}/cancel", headers=headers).status_code == 200
    release.set()
    app.state.tasks.wait_until_terminal(ctx.id, 2)
    app.state.tasks.shutdown()


def test_unknown_task_and_unsupported_action(settings):
    app = create_app(settings)
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}
    assert client.post("/api/activity/nope/pause", headers=headers).status_code == 404
    ctx = app.state.tasks.submit(TaskSpec(kind="model_prepare", worker=lambda t: None, can_pause=False))
    app.state.tasks.wait_until_terminal(ctx.id, 2)
    assert client.post(f"/api/activity/{ctx.id}/pause", headers=headers).status_code == 409
    app.state.tasks.shutdown()
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_activity_api.py -q`
Expected: FAIL，无 `/api/activity`，`app.state.tasks` 不存在。

- [ ] **Step 3: 实现 API 与 app.state**

- `activity.py`：router + 三个 POST；捕获 `TaskNotFound` → 404、`TaskActionUnavailable` → 409。
- `create_app`：`tasks = TaskCenter(bus.publish)`；`app.state.tasks = tasks`；include router；lifespan 的 `finally` 调用 `tasks.shutdown()`（先不删旧 runner，后续任务替换）。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_activity_api.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_tasks.py engine/tests/test_activity_api.py -q`
Expected: PASS。

---

### Task 5: 目录发现进度与取消

**Files:**
- Modify: `engine/assetfinder/indexing/scanner.py`
- Test: `engine/tests/test_scanner.py`

**Interfaces:**
- Produces: `discover_workspace(root, exclude_globs, *, on_scan: Callable[[int], None] | None = None, checkpoint: Callable[[], None] | None = None) -> list[DiscoveredAsset]`
- `on_scan(scanned_files)` 在遍历中每约 1000 个条目调用一次，并在结束时至少调用一次。
- `checkpoint()` 在每个分类循环中每约 1000 个条目调用一次，并在遍历结束/循环开始时调用一次。

- [ ] **Step 1: 写失败测试**

```python
def test_discover_reports_scanned_count_and_checkpoints(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "a.png")
    scanned = []
    checks = []

    assets = discover_workspace(
        tmp_path,
        [],
        on_scan=scanned.append,
        checkpoint=lambda: checks.append(1),
    )

    assert assets
    assert scanned and scanned[-1] >= 1
    assert checks


def test_discover_stops_when_checkpoint_raises(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "a.png")

    with pytest.raises(TaskCanceled):
        discover_workspace(tmp_path, [], checkpoint=lambda: (_ for _ in ()).throw(TaskCanceled()))
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_scanner.py -q`
Expected: FAIL，函数不接受新参数。

- [ ] **Step 3: 实现回调**

- `_walk_files(root, exclude_globs, on_scan, checkpoint)`：遍历中每 1000 个条目调用 `on_scan(seen)`、`checkpoint()`；结束时调用一次 `on_scan(seen)`。
- `discover_workspace` 把 `checkpoint` 传给三个分类循环，每个循环每 1000 次调用一次；循环开始先调用一次。
- `checkpoint`/`on_scan` 为 None 时保持旧行为。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_scanner.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_scanner.py -q`
Expected: PASS。

---

### Task 6: IndexPipeline 三阶段与逐项上报

**Files:**
- Modify: `engine/assetfinder/indexing/pipeline.py`
- Test: `engine/tests/test_pipeline.py`

**Interfaces:**
- Produces:
  - `IndexPipeline.run(task: TaskContext, workspace: Workspace) -> None`
  - 内部 `IndexRun` dataclass（workspace/assets/existing/...）。
  - `_build_record(..., task: TaskContext)` 在解析/缩略图/渲染/向量化/写库前调用 `task.set_step(...)`。
- Consumes: `TaskContext`、`Pipeline/Stage`、scanner 回调。

- [ ] **Step 1: 更新测试辅助并写失败测试**

在 `engine/tests/conftest.py` 增加：

```python
from assetfinder.core.tasks import TaskCenter, TaskSpec
from assetfinder.core.workspaces import get_workspace

@pytest.fixture
def task_center():
    center = TaskCenter(lambda *_: None, throttle_seconds=0)
    yield center
    center.shutdown()


def run_index(center, pipeline, db, workspace_id):
    workspace = get_workspace(db, workspace_id)
    ctx = center.submit(
        TaskSpec(
            kind="index_scan",
            subject_id=workspace.id,
            subject_name=workspace.name,
            serial_group="index",
            dedupe_key=workspace.id,
            can_pause=True,
            can_cancel=True,
            worker=lambda task: pipeline.run(task, workspace),
        )
    )
    assert center.wait_until_terminal(ctx.id, 30)
    return ctx
```

把现有 `pipeline.scan_workspace(ws.id)` 测试改为 `run_index(task_center, pipeline, db, ws.id)`，并保留 summary 断言：终态快照的 `total/failed` 代替 `ScanSummary`。新增：

```python
def test_scan_reports_discover_phase(settings, db, tmp_path, monkeypatch, task_center):
    import assetfinder.indexing.pipeline as pipeline_module
    pipeline = _pipeline(settings, db)
    workspace = add_workspace(db, str(tmp_path))
    seen = []

    def fake_discover(root, exclude, **kwargs):
        seen.append(task_center.snapshot()["active"][0]["phase"])
        return []

    monkeypatch.setattr(pipeline_module, "discover_workspace", fake_discover)
    run_index(task_center, pipeline, db, workspace.id)
    assert seen == ["discover"]
    assert task_center.snapshot()["recent"][0]["state"] == "succeeded"


def test_scan_reports_current_item_and_step(settings, db, sample_tree, task_center, monkeypatch):
    pipeline = _pipeline(settings, db)
    workspace = add_workspace(db, str(sample_tree))
    reached = threading.Event()
    release = threading.Event()

    def slow_embed(record):
        reached.set()
        release.wait(2)
        return False

    monkeypatch.setattr(pipeline, "_embed_asset", slow_embed)
    ctx = task_center.submit(
        TaskSpec(kind="index_scan", worker=lambda task: pipeline.run(task, workspace), can_pause=True)
    )
    assert reached.wait(5)
    active = next(t for t in task_center.snapshot()["active"] if t["id"] == ctx.id)
    assert active["item"] == "a"
    assert active["step"] == "embed"
    release.set()
    assert task_center.wait_until_terminal(ctx.id, 10)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_pipeline.py -q`
Expected: FAIL，`run` 不存在。

- [ ] **Step 3: 重构 pipeline.py**

- 新增 `IndexRun`（workspace、assets、existing、existing_files、needs_reindex、counters）。
- `run` = `Pipeline([Stage("discover", self._discover), Stage("process", self._process), Stage("finalize", self._finalize)]).run(task, IndexRun(...))`。
- `_discover`：设置 `task.set_controls(can_pause=True, can_cancel=True)`；调用 scanner 时传 `on_scan=lambda n: (task.set_progress(n, None), task.checkpoint())` 与 `checkpoint=task.checkpoint`。
- `_process`：`task.set_controls(True, True)`；`task.set_total(len(assets))`；循环 `task.checkpoint()`、`task.set_item(display_name)`、`_build_record(..., task=task)`、写入、`task.advance()`；单项异常 `task.add_failed()`。写库前若已取消则抛 `TaskCanceled`；捕获 `sqlite3.IntegrityError` 且 workspace 已不存在时同样按取消退出，避免删除竞态污染日志。
- `_finalize`：`task.set_controls(can_pause=False, can_cancel=True)`；删除清理、`task.set_step("optimize")`、`task.checkpoint()`、`vectors.optimize()`、`touch_workspace_scan`。
- `_build_record` 在各子步骤前 `task.set_step("parse"/"thumbnail"/"spine_render"/"embed"/"save")`。
- 删除 `IndexStatus`、`ScanSummary`、`_set_status` 与所有索引进度发布；**保留 `asset_changed` 发布**（前端实时刷新搜索结果仍依赖它）。`scan_workspace` 删除。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_pipeline.py engine/tests/test_scanner.py engine/tests/test_tasks.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_pipeline.py -q`
Expected: PASS。

---

### Task 7: IndexService、工作区触发、watcher、删除取消与旧接口清理

**Files:**
- Create: `engine/assetfinder/indexing/service.py`
- Delete: `engine/assetfinder/indexing/runner.py`
- Modify: `engine/assetfinder/indexing/watcher.py`
- Modify: `engine/assetfinder/api/workspaces.py`
- Modify: `engine/assetfinder/app.py`
- Modify: `engine/assetfinder/indexing/__init__.py`（如导出）
- Delete: `engine/assetfinder/api/index.py` 及其 router 引用
- Test: `engine/tests/test_workspaces.py`、`engine/tests/test_watcher.py`、`engine/tests/test_app_wiring.py`

**Interfaces:**
- Produces:
  - `IndexService(pipeline: IndexPipeline, tasks: TaskCenter)`
  - `IndexService.request_scan(workspace_id: str, trigger: str) -> TaskContext`
  - `IndexService.cancel_subject(workspace_id: str) -> list[str]`
  - watcher 构造参数从 `IndexRunner` 改为 `IndexService`。
- `POST /api/workspaces/{id}/scan` 返回 `{"started": true, "task_id": ...}`（提交任务；串行组会排队）。

- [ ] **Step 1: 写失败测试**

```python
def test_api_add_submits_index_task(settings, tmp_path, monkeypatch):
    app = create_app(settings)
    # 让索引任务阻塞，保证能在 active 快照里看到
    monkeypatch.setattr(app.state.index_service, "request_scan", lambda workspace_id, trigger: app.state.tasks.submit(
        TaskSpec(kind="index_scan", subject_id=workspace_id, trigger=trigger, worker=lambda task: task.checkpoint(), can_pause=True)
    ))
    client = TestClient(app)
    created = client.post(
        "/api/workspaces",
        json={"path": str(tmp_path)},
        headers={"X-AssetFinder-Token": settings.token},
    )
    task = next(t for t in app.state.tasks.snapshot()["active"] if t["subject_id"] == created.json()["id"])
    assert task["kind"] == "index_scan"
    assert task["trigger"] == "workspace_added"
    app.state.tasks.cancel(task["id"])
    app.state.tasks.shutdown()


def test_delete_workspace_cancels_its_task(settings, tmp_path, monkeypatch):
    app = create_app(settings)
    running = threading.Event()
    monkeypatch.setattr(app.state.index_service, "request_scan", lambda workspace_id, trigger: app.state.tasks.submit(
        TaskSpec(kind="index_scan", subject_id=workspace_id, worker=lambda task: (running.set(), task.checkpoint()), can_cancel=True)
    ))
    client = TestClient(app)
    headers = {"X-AssetFinder-Token": settings.token}
    created = client.post("/api/workspaces", json={"path": str(tmp_path)}, headers=headers).json()
    running.wait(2)
    assert client.delete(f"/api/workspaces/{created['id']}", headers=headers).status_code == 200
    snap = app.state.tasks.snapshot()
    assert snap["active"] == []
    assert any(t["subject_id"] == created["id"] and t["state"] == "canceled" for t in snap["recent"])
    app.state.tasks.shutdown()
```

同时更新 `test_watcher.py` 的构造与触发断言（`trigger == "watcher"`），`test_app_wiring.py` 断言 `app.state.index_service` 存在且 `runner` 不再使用。

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_workspaces.py engine/tests/test_watcher.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现 service 与接线**

- `IndexService.request_scan`：读取 workspace；提交 `TaskSpec(kind="index_scan", subject_id/name, trigger, serial_group="index", dedupe_key=workspace.id, can_pause=True, can_cancel=True, worker=lambda task: pipeline.run(task, workspace))`。
- `cancel_subject` 委托 `tasks.cancel_subject`。
- `workspaces.py`：创建/启用 → `_request_scan(request, workspace, trigger="workspace_added"/"workspace_enabled")`；删除 → `cancel_subject` + `wait_until_terminal`（最多 5 秒）再删库。
- `DELETE` 后刷新 watcher。
- `watcher.py`：`WorkspaceWatcher(index_service)`；`_flush` 调 `request_scan(id, "watcher")`。
- `app.py`：构造 `IndexService`，`app.state.index_service`；lifespan 自动扫描用 `request_scan(..., trigger="startup")`；移除 `IndexRunner`/`api/index`。
- `api/workspaces.py` 增加 `POST /api/workspaces/{id}/scan`（从 index.py 迁移），返回 task id。
- 删除 `api/index.py` 的 router include；删除 `index_progress`/`index_finished` 发布。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_workspaces.py engine/tests/test_watcher.py engine/tests/test_app_wiring.py engine/tests/test_pipeline.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests -q`
Expected: PASS（模型/VLM 旧测试若依赖旧事件，先在后续任务中更新；如暂时失败，记录并继续）。

---

### Task 8: 模型下载器改为 Task 控制 + 校验步骤

**Files:**
- Modify: `engine/assetfinder/models/downloader.py`
- Test: `engine/tests/test_downloader.py`

**Interfaces:**
- Produces:
  - `ModelDownloader.download(task: TaskContext, on_progress: Callable[[int, int], None]) -> Path`
    - `on_progress(file_index, downloaded_bytes_in_file)`
    - 暂停用 `task.poll()`：关闭流、保留 `.part`，`task.wait_until_resumed()` 后 Range 续传。
    - 校验时 `task.set_step("verify")`；下载时 `task.set_step("download")`。
    - 取消抛 `TaskCanceled`；旧的 `DownloadPaused` 删除。

- [ ] **Step 1: 写失败测试**

用现有 `test_downloader.py` 的本地/假 HTTP 方式，新增：

```python
def test_download_pauses_and_resumes_with_range(settings, task_center, monkeypatch):
    # 第一次流读取到一半时 pause；断言连接关闭、.part 保留；resume 后第二次请求带 Range
    ...


def test_download_reports_verify_step(settings, task_center):
    # 下载完成后快照 step == "verify" 或已进入下一步
    ...
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_downloader.py -q`
Expected: FAIL。

- [ ] **Step 3: 改写下载循环**

- 每写一个 chunk 调 `task.poll()`，再调 `on_progress(file_index, downloaded)`。
- `TaskPaused` 时退出 `with httpx.stream(...)`，调用 `task.wait_until_resumed()`，循环重试同一 URL（`start` 从 `.part` 重新计算）。
- 校验前 `task.set_step("verify")`；哈希循环每 1MB 调 `task.checkpoint()`。
- 镜像回退、完整性错误、删除坏文件逻辑保持不变。
- 删除 `DownloadPaused` 与 `pause_event` 参数。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_downloader.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_downloader.py -q`
Expected: PASS。

---

### Task 9: ModelManager 准备流水线与领域状态收敛

**Files:**
- Modify: `engine/assetfinder/models/manager.py`
- Modify: `engine/assetfinder/api/models.py`
- Modify: `engine/assetfinder/api/session.py`
- Test: `engine/tests/test_model_manager.py`、`engine/tests/test_activity_api.py`（补充）

**Interfaces:**
- Produces:
  - `ModelStatus(state: str, error: str | None = None)`（删除 downloaded/total/speed）
  - `ModelManager(settings, manifest, embedder_factory, publish, tasks: TaskCenter, request_backfill: Callable[[], None])`
  - `ModelManager.prepare() -> TaskContext`
  - `ModelManager.start_if_installed()` → 已安装时提交 load-only 任务
  - `GET /api/models` 返回 `{id,name,version,size,state,error}` 列表
  - `POST /api/models/{id}/download` → `{"started": true, "task_id": ...}`；重复提交由 TaskCenter 去重/排队。
- 删除：`/api/models/{id}/pause`、`/api/models/{id}/retry`、`model_state` 进度事件。

- [ ] **Step 1: 写失败测试**

```python
def test_prepare_downloads_verifies_and_loads(settings, task_center, fake_embedder, monkeypatch):
    manager = ModelManager(settings, manifest, lambda path: fake_embedder, lambda *_: None, task_center, lambda: None)
    monkeypatch.setattr(manager, "_is_installed", lambda: False)
    # 用假 downloader 让 download(task, on_progress) 直接成功并调用 on_progress
    ...
    ctx = manager.prepare()
    assert task_center.wait_until_terminal(ctx.id, 5)
    assert task_center.snapshot()["recent"][0]["state"] == "succeeded"
    assert task_center.snapshot()["recent"][0]["phase"] == "load"
    assert manager.status().state == "ready"


def test_installed_model_only_loads(settings, task_center, fake_embedder):
    manager = ...
    ctx = manager.start_if_installed()
    assert ctx is not None
    ...
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_model_manager.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现 prepare 流水线**

- `ModelPrepareRun` 持有 manager/文件/embedder。
- Stage `download`：`set_controls(can_pause=True, can_cancel=True)`；若已安装直接跳过；逐文件调用 downloader，按文件偏移计算总字节进度；结束前完成校验（校验 step 由 downloader 设置）。
- Stage `load`：`set_controls(can_pause=False, can_cancel=False)`；manager 状态 loading；`embedder.load()`；ready；`task.set_step("load")`。
- 失败：捕获异常，manager 状态 error，重新抛出交给 TaskCenter 标记 failed。
- `prepare()` 提交 `TaskSpec(kind="model_prepare", serial_group="model_prepare", dedupe_key=manifest.id, can_pause=True, can_cancel=True, worker=...)`；返回 TaskContext。
- `start_if_installed()`：已安装 → `prepare()`；否则返回 None，状态 missing。
- manager 不再自建线程；删除 `_thread/_pause_event/_download_worker/_load_worker`。
- 加载成功后调用 `request_backfill()`（Task 10 实现具体提交）。
- `api/models.py` 收敛；`session.py` 只返回 `{status, error}`。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_model_manager.py engine/tests/test_activity_api.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_model_manager.py engine/tests/test_tasks.py -q`
Expected: PASS。

---

### Task 10: 向量回填流水线

**Files:**
- Create: `engine/assetfinder/indexing/backfill.py`
- Modify: `engine/assetfinder/core/assets_store.py`
- Modify: `engine/assetfinder/app.py`
- Test: `engine/tests/test_backfill.py`

**Interfaces:**
- Produces:
  - `count_assets_without_embeddings(db, version: str) -> int`
  - `assets_without_embeddings_after(db, version: str, after_id: str | None, limit: int) -> list[AssetRecord]`（按 id 升序游标）
  - `EmbeddingBackfill(pipeline: IndexPipeline, tasks: TaskCenter)`
  - `EmbeddingBackfill.request() -> TaskContext | None`：无缺失返回 None；提交 `TaskSpec(kind="embedding_backfill", serial_group="embedding_backfill", can_pause=True, can_cancel=True, ...)`
- 回填 worker：`task.set_total(count)`；游标分批；失败项本轮跳过并 `task.add_failed()`；游标耗尽结束。

- [ ] **Step 1: 写失败测试**

```python
def test_backfill_processes_all_missing_once(settings, db, sample_tree, task_center, fake_embedder):
    pipeline = ...
    pipeline.scan_workspace  # 已不存在；用 index service 先建索引
    backfill = EmbeddingBackfill(pipeline, task_center)
    ctx = backfill.request()
    assert task_center.wait_until_terminal(ctx.id, 10)
    task = task_center.snapshot()["recent"][0]
    assert task["state"] == "succeeded"
    assert task["done"] == task["total"]


def test_backfill_skips_failed_items_without_looping(..., monkeypatch):
    # 让一个资产编码永远失败；断言任务仍然结束，failed >= 1，done == total
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_backfill.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现回填**

- `assets_store` 增加 count 与游标查询（`id > ? order by id limit ?`），保留旧函数给调用点或删除（若无人使用）。
- `EmbeddingBackfill` 使用 `IndexPipeline._embed_asset`/`set_embedder`；worker 循环：每批 200 条，`task.checkpoint()`、`set_item(display_name)`、`set_step("embed")`、尝试编码、成功 advance、失败 add_failed；游标推进到本批最后 id。
- `app.py`：构造 `EmbeddingBackfill`，传给 ModelManager 的 `request_backfill`。
- `pages/api`（无新接口；任务进入活动中心）。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_backfill.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_backfill.py engine/tests/test_model_manager.py -q`
Expected: PASS。

---

### Task 11: VLM 准备与标注流水线

**Files:**
- Modify: `engine/assetfinder/vlm/manager.py`
- Modify: `engine/assetfinder/vlm/runner.py`
- Modify: `engine/assetfinder/api/vlm.py`
- Modify: `engine/assetfinder/app.py`
- Test: `engine/tests/test_vlm.py`

**Interfaces:**
- Produces:
  - `VlmStatus(state, runtime, port, error)`（删除 downloaded/total/speed/annotating/paused/done/annotate_total/annotate_error）
  - `VlmManager(settings, tasks: TaskCenter)`；`prepare() -> TaskContext`；`ensure_runtime(task: TaskContext) -> str`；`wait_until_ready(task: TaskContext) -> str`；`stop_runtime()` 保留。
  - `VlmAnnotatePipeline.start(workspace_id: str | None, limit: int) -> tuple[bool, str | None]`（started, task_id）
  - `POST /api/vlm/annotate` → `{"started": true, "task_id": ...}` 或 `{"started": false, "reason": "no_candidates"}`
  - `POST /api/vlm/runtime/stop` 保留。
- 删除：`/api/vlm/download/pause|retry`、`/api/vlm/pause|resume|stop`、`vlm_state`/`vlm_progress` 事件。

- [ ] **Step 1: 写失败测试**

```python
def test_annotate_no_candidates_returns_not_started(settings, monkeypatch):
    app = create_app(settings)
    monkeypatch.setattr(app.state.vlm_manager, "status", lambda: VlmStatus(state="ready", runtime="ready"))
    r = TestClient(app).post("/api/vlm/annotate", json={}, headers={"X-AssetFinder-Token": settings.token})
    assert r.status_code == 200
    assert r.json() == {"started": False, "reason": "no_candidates"}


def test_annotate_creates_task_with_runtime_and_progress(settings, db, sample_tree, task_center, monkeypatch):
    # 索引样例；fake manager.wait_until_ready/annotate
    # 提交后断言 phase 依次 start_runtime/annotate/flush，终态 succeeded
    ...


def test_annotate_cancel_stops_task_but_runtime_stays(...):
    ...
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_vlm.py -q`
Expected: FAIL。

- [ ] **Step 3: 实现 VLM 流水线**

- `VlmManager.prepare`：复用 `ModelDownloader`（Task 8），提交 `vlm_prepare` 任务；领域状态 ready。
- `ensure_runtime(task)`/`wait_until_ready(task)`：等待循环每 1 秒 `task.checkpoint()`；错误写入任务。
- `VlmAnnotatePipeline`：`start_runtime`（set_controls(pause=False, cancel=True)）→ `annotate`（True/True，total=candidates，逐项 item/step/advance/failed）→ `flush`（False/True）。
- `start`：无候选返回 `(False, None)`；否则提交 `vlm_annotate` 任务（serial_group/dedupe），返回 `(True, ctx.id)`。
- `app.py`：构造并接线；lifespan 不再调用 `vlm_runner.stop()`；shutdown 由 TaskCenter 处理。
- API 收敛；`VlmPanel` 后续接活动数据。

- [ ] **Step 4: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_vlm.py engine/tests/test_activity_api.py -q`
Expected: PASS

- [ ] **Step 5: Checkpoint**

Run: `uv run --project engine pytest engine/tests/test_vlm.py -q`
Expected: PASS。

---

### Task 12: 清理旧事件/接口与全量引擎测试

**Files:**
- Modify: `engine/assetfinder/api/__init__.py`（如导出）
- Modify: `engine/assetfinder/app.py`
- Delete: `engine/assetfinder/indexing/runner.py`（Task 7 已删）
- Delete: `engine/assetfinder/api/index.py`（Task 7 已删）
- Tests: `engine/tests/*`

- [ ] **Step 1: 搜索遗留引用**

Run: `rg "IndexRunner|IndexStatus|ScanSummary|index_progress|index_finished|model_state|vlm_state|vlm_progress|DownloadPaused|/api/index|/api/models/.*/pause|/api/vlm/pause|/api/vlm/resume|/api/vlm/stop" engine desktop`
Expected: 只剩计划中保留的 `/api/vlm/runtime/stop` 与必要测试。

- [ ] **Step 2: 删除遗留代码与事件**

- 删除旧状态 dataclass、发布调用、未使用的导入。
- 确认 `EventBus` 只剩 `activity` 与 `asset_changed` 两类发布。
- 更新 `test_app_wiring.py`：断言 `app.state.tasks/index_service/vlm_service/...`，不再断言旧 runner。

- [ ] **Step 3: 全量测试**

Run: `uv run --project engine pytest engine/tests -q`
Expected: PASS（允许 `ASSETFINDER_TEST_MODEL`/symlink 跳过）。

- [ ] **Step 4: Checkpoint**

Run: `uv run --project engine pytest engine/tests -q`
Expected: PASS。

---

### Task 13: 前端活动标签、摘要与纯函数测试

**Files:**
- Create: `desktop/src/renderer/src/features/activity/activityLabels.ts`
- Create: `desktop/src/renderer/src/features/activity/activitySummary.ts`
- Create: `desktop/src/renderer/src/features/activity/activitySummary.test.ts`
- Modify: `desktop/src/shared/types.ts`

**Interfaces:**
- Produces:
  - `ActivityTask`/`ActivitySnapshot` 类型（字段与后端快照一致；`total: number | null`，时间为 `number | null`）
  - `taskTitle(task)`, `phaseLabel(key)`, `stepLabel(key)`, `stateLabel(key)`, `triggerLabel(key)`
  - `summarizeActivity(snapshot): { header: string; statusBar: string; runningCount: number; hasFailure: boolean }`
  - `formatDuration(seconds)`, `formatEta(task, now)`

- [ ] **Step 1: 写失败测试**

```ts
it("summarizes the primary running task", () => {
  expect(summarizeActivity({ active: [task({ kind: "index_scan", phase: "process", done: 123, total: 531 })], recent: [] }).header)
    .toBe("正在索引 123/531");
});

it("summarizes discovery by scanned count", () => {
  ... phase: "discover", done: 120000, total: null => "正在扫描目录 · 12.0 万文件"
});

it("formats eta from phase progress", () => {
  expect(formatEta({ ...task, done: 100, total: 400, state: "running", phase_started_at: 1000 }, 1010))
    .toBe("预计剩余 30 秒");
});

it("does not crash on null totals", () => { ... });
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pnpm --dir desktop test -- src/renderer/src/features/activity/activitySummary.test.ts`
Expected: FAIL。

- [ ] **Step 3: 实现标签与摘要**

- 中文映射：kind/phase/step/state/trigger，缺省显示原始 key。
- 摘要优先级：running/canceling > paused > queued；取第一个非终态任务。
- 字节/数量格式化：`12345 → "12,345"`；扫描文件数用“万”。
- ETA：`phase_started_at` 起算，`done>0 && total>done && state==="running"` 才计算；否则空字符串。
- `types.ts` 增加活动类型；删除 `IndexStatus`。

- [ ] **Step 4: 运行测试确认通过**

Run: `pnpm --dir desktop test -- src/renderer/src/features/activity/activitySummary.test.ts && pnpm --dir desktop typecheck`
Expected: PASS。

- [ ] **Step 5: Checkpoint**

Run: `pnpm --dir desktop test`
Expected: 现有测试仍通过（旧 status 测试将在 Task 15 删除）。

---

### Task 14: ActivityProvider、Header 入口、状态栏与抽屉

**Files:**
- Create: `desktop/src/renderer/src/features/activity/ActivityProvider.tsx`
- Create: `desktop/src/renderer/src/features/activity/ActivityIndicator.tsx`
- Create: `desktop/src/renderer/src/features/activity/ActivityDrawer.tsx`
- Create: `desktop/src/renderer/src/features/activity/ActivityDrawer.test.tsx`
- Modify: `desktop/src/renderer/src/main.tsx`
- Modify: `desktop/src/renderer/src/app/App.tsx`
- Modify: `desktop/src/renderer/src/features/status/StatusBar.tsx`
- Delete: `desktop/src/renderer/src/shared/useIndexStatus.ts`
- Delete: `desktop/src/renderer/src/shared/status.ts`
- Delete: `desktop/src/renderer/src/shared/status.test.ts`

**Interfaces:**
- Produces:
  - `ActivityProvider`：一条 EventSource + 首次 `GET /api/activity`；暴露 `{ activity, dataVersion, runAction }`
  - `useActivity()` hook
  - `runAction(taskId, "pause" | "resume" | "cancel") -> Promise<void>`
- `dataVersion`：`asset_changed` 节流 1s；任务离开 active 集合时立即递增。
- Header 右侧显示 `ActivityIndicator`；点击打开 `ActivityDrawer`。
- StatusBar 使用同一快照，不再自己订阅。

- [ ] **Step 1: 写失败测试**

```tsx
it("renders running, queued, recent and failure controls", () => {
  render(<ActivityDrawer open onClose={() => {}} activity={snapshot} onAction={() => {}} />);
  expect(screen.getByText("索引素材库 · shizi-animation")).toBeInTheDocument();
  expect(screen.getByText(/处理素材/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "暂停" })).toBeInTheDocument();
  expect(screen.getByText(/排队中/)).toBeInTheDocument();
  expect(screen.getByText(/失败/)).toBeInTheDocument();
});

it("hides controls the task does not support", () => {
  render(... can_pause: false, can_cancel: false ...);
  expect(screen.queryByRole("button", { name: "暂停" })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "停止" })).not.toBeInTheDocument();
});
```

- [ ] **Step 2: 运行测试确认失败**

Run: `pnpm --dir desktop test -- src/renderer/src/features/activity/ActivityDrawer.test.tsx`
Expected: FAIL。

- [ ] **Step 3: 实现 Provider 与组件**

- Provider：`useEffect` 首次 fetch `/api/activity`（带 token），建立 `EventSource(buildSseUrl(...))`；`onmessage` 中 `payload.type === "activity"` 更新快照；`asset_changed` 节流 bump dataVersion；比较 active id 集合，有任务离开则立即 bump。
- `runAction`：`POST /api/activity/{id}/{action}`，失败抛出由抽屉 `message.error`。
- `ActivityIndicator`：按摘要显示 spinner/文本/失败红点；点击打开。
- `ActivityDrawer`：标题“引擎活动”，进行中/排队/最近三段；进度条（不确定时用 `percent` 动画或仅文字）；暂停/继续/停止按钮按 `can_pause/can_cancel/state` 显隐；错误文本；空状态。
- App：`const { activity, dataVersion, runAction } = useActivity();` 删除 EventSource/定时器；`useEffect(() => { void queryClient.invalidateQueries({queryKey:["search"]}); }, [dataVersion])`；workspaces fetch 继续用 `dataVersion`；Header 加入 `ActivityIndicator`；渲染 `ActivityDrawer`。
- `StatusBar`：接收 `activity`、`onOpen`，显示 `summarizeActivity().statusBar`；点击打开。
- 删除旧的 `useIndexStatus/status.ts/test` 引用。
- `main.tsx` 用 `<ActivityProvider>` 包裹 `<App />`。

- [ ] **Step 4: 运行测试与类型检查**

Run: `pnpm --dir desktop test && pnpm --dir desktop typecheck`
Expected: PASS。

- [ ] **Step 5: Checkpoint**

Run: `pnpm --dir desktop test`
Expected: PASS。

---

### Task 15: 设置页面板、搜索 loading 与类型收敛

**Files:**
- Modify: `desktop/src/shared/types.ts`
- Modify: `desktop/src/renderer/src/features/models/useModelStatus.ts`
- Modify: `desktop/src/renderer/src/features/models/ModelPanel.tsx`
- Modify: `desktop/src/renderer/src/features/vlm/useVlmStatus.ts`
- Modify: `desktop/src/renderer/src/features/vlm/VlmPanel.tsx`
- Modify: `desktop/src/renderer/src/features/search/useSearch.ts`
- Modify: `desktop/src/renderer/src/features/search/SearchBar.tsx`
- Modify: `desktop/src/renderer/src/app/App.tsx`
- Tests: `desktop/src/renderer/src/features/search/SearchBar.test.tsx`（如已有则扩展）

**Interfaces:**
- `ModelInfo`: `{id,name,version,size,state,error}`；`VlmInfo`: `{id,name,version,size,state,error,runtime,port}`。
- `SearchResult` 增加 `isFetching: boolean`；SearchBar 增加 `searching: boolean` 与 `pasting: boolean`（或 `busy`）。
- `ModelPanel`/`VlmPanel` 从 `useActivity()` 找对应 active/recent 任务：显示进度；暂停/继续/停止走 `runAction`；开始/重试只调用开始端点。
- `VlmPanel` 保留无候选 toast（key 去重）与“停止运行时”。

- [ ] **Step 1: 写失败测试**

```tsx
it("shows search progress while fetching", () => {
  render(<SearchBar ... searching />);
  expect(screen.getByText("搜索中…")).toBeInTheDocument();
});
```

（如现有测试结构不适合渲染 SearchBar，则至少为 `useSearch` 的 `isFetching` 映射写纯函数测试；不要为了测试把 hook 拆散。）

- [ ] **Step 2: 运行测试确认失败**

Run: `pnpm --dir desktop test -- src/renderer/src/features/search/SearchBar.test.tsx`
Expected: FAIL。

- [ ] **Step 3: 实现**

- 收敛类型与面板数据源；面板只轮询领域状态，进度/控制来自活动上下文。
- `useSearch` 返回 `isFetching: query.isFetching`；App 传给 SearchBar；SearchBar 显示 `搜索中…` 与 `<Spin size="small" />`。
- App 的 `onPasteImage` 增加 `pasting` 状态，上传/编码期间显示 `正在识别参考图…` 并忽略重复粘贴。
- VLM 模型/运行时按钮：`下载`→`/api/vlm/download`；`开始标注`→`/api/vlm/annotate`；`停止运行时`→`/api/vlm/runtime/stop`。标注成功开始后弹出一条 `message.success("已开始标注，可在顶部“引擎活动”查看进度")`。
- 模型面板：`下载/重试`→`/api/models/{id}/download`；暂停/继续走 `runAction`。

- [ ] **Step 4: 运行测试与类型检查**

Run: `pnpm --dir desktop test && pnpm --dir desktop typecheck`
Expected: PASS。

- [ ] **Step 5: Checkpoint**

Run: `pnpm --dir desktop test && pnpm --dir desktop typecheck`
Expected: PASS。

---

### Task 16: 文档、全量验证与大库手工验收

**Files:**
- Modify: `docs/architecture.md`
- Modify: `docs/development.md`
- Modify: `docs/superpowers/specs/2026-12-15-engine-task-activity-design.md`（状态改为已实现）

- [ ] **Step 1: 更新文档**

- 架构文档新增“任务与活动中心”：Task/Pipeline/TaskContext、状态机、串行组、事件契约、旧接口移除。
- 开发文档更新：活动 API、SSE、日志、验收步骤；删除旧状态接口说明。
- 设计文档状态改为“已实现（2026-12-15）”。

- [ ] **Step 2: 全量测试**

Run:
```
uv run --project engine pytest engine/tests -q
pnpm --dir desktop test
pnpm --dir desktop typecheck
```
Expected: 全部 PASS（允许已标记跳过）。

- [ ] **Step 3: 引擎手工验证**

用样例库启动引擎，验证：
- `GET /api/activity` 阶段/进度；
- 暂停/继续/取消；
- 删除扫描中的素材库无 FK；
- 模型下载/加载/回填任务；
- VLM 标注 `start_runtime → annotate → flush`；
- 日志 `logs/engine.log`。

- [ ] **Step 4: 桌面手工验证**

`ASSETFINDER_DATA_DIR=<临时数据目录> pnpm --dir desktop dev`：
- 添加样例库，Header 显示扫描/索引；
- 抽屉显示阶段/当前素材/ETA/失败；
- 索引中暂停/继续/停止；
- 设置页模型/VLM 控制与活动进度同源；
- 搜索 loading。

- [ ] **Step 5: 大库验证**

用 `D:\work\zuoyebang\shizi-animation` 验证：
- 发现阶段显示已扫描文件数；
- 可随时停止；
- 索引期间搜索有 loading；
- UI 无事件风暴卡顿。

- [ ] **Step 6: 打包**

Run: `uv run --project engine python scripts/package_app.py`
Expected: `desktop/dist/AssetFinder-0.1.0-setup.exe` 生成；静默安装后启动验证活动中心。