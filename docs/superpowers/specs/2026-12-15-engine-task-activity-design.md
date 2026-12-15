# AssetFinder 引擎任务与活动中心设计

日期：2026-12-15
状态：已实现（2026-12-15）
关联：`docs/architecture.md`、`docs/development.md`

## 1. 背景与问题

用户在安装版中添加素材库后，长时间看不到引擎在做什么：索引进度、当前阶段、失败原因、VLM 标注进度都没有一个稳定的展示位置。排查后确认，问题不是“少一个进度条”，而是后台工作没有统一的执行与上报模型。

当前引擎中的长任务分散在三个子系统：

| 任务 | 触发 | 现状 | 用户可见性 |
| --- | --- | --- | --- |
| 目录发现 + 单资产索引 + 收尾 | 启动、添加/启用素材库、watchdog、手动 | `IndexPipeline` + `IndexRunner` 各自维护线程、状态、暂停 | 只有一个底部状态栏；阶段、当前素材、向量整理都不可见 |
| CLIP 模型下载/加载、向量回填 | 启动检测、设置页下载、模型加载完成 | `ModelManager` 维护下载线程、加载线程、回填线程和 `ModelStatus` | 设置页有下载/加载状态；回填完全静默 |
| VLM 下载、运行时启动、标注 | 设置页下载/开始标注 | `VlmManager` + `VlmRunner` 各自维护线程、状态、暂停 | 进度只在设置抽屉；关掉抽屉后完全不可见 |

具体问题：

1. **三套状态源**：`/api/index/status`、`/api/models`、`/api/vlm/status` 各自为政，前端分别轮询/订阅，无法表达“引擎整体在做什么”。
2. **没有任务/阶段模型**：索引只有整批 `done/total`。扫描目录、解析、缩略图、Spine 渲染、CLIP 编码、写库、LanceDB `optimize` 这些阶段没有任何上报；单个 Spine 渲染或模型编码时，计数会停住。
3. **隐蔽的后台工作**：`backfill_embeddings`、启动迁移、向量库整理都没有事件；模型下载完成后的 SHA256 校验也没有独立状态，会停在 100%。
4. **控制逻辑重复**：索引、下载、标注各自实现暂停/继续/停止；删除正在扫描的素材库不会取消扫描，继续写库会报 `FOREIGN KEY constraint failed`。
5. **VLM 活动藏在设置里**：标注开始后只有设置抽屉能看到进度，主界面没有任何提示。
6. **启动阶段不可见**：引擎进程启动、迁移、模型加载发生在主窗口出现之前，用户只看到“没反应”。

## 2. 目标与非目标

### 目标

- 在引擎侧建立统一的 **Task（任务）** 与 **Pipeline（流水线）** 抽象：所有长任务都通过同一套生命周期、进度、阶段、控制与事件上报。
- 任务中心成为“引擎正在做什么”的唯一事实来源；前端一次获取 + 一条 SSE 连接即可展示全部活动。
- 主界面常驻活动入口，展示当前任务摘要；抽屉展示任务卡片：阶段、当前素材、进度、耗时/ETA、失败数、暂停/继续/停止、最近完成/失败记录。
- 统一控制语义：暂停、继续、取消、排队；删除素材库时取消其任务，修复扫描期间删除导致的 FK 错误。
- 把索引、模型准备/回填、VLM 准备/标注重构为 Pipeline；移除各模块自建的进度状态与旧事件/接口。
- 保持现有功能不变：自动扫描、watchdog 增量、模型下载/校验/加载、VLM 运行时/标注、检索、MCP 只读。

### 非目标

- 不做通用分布式任务框架、持久化任务队列或跨进程调度；任务只存在于当前引擎进程内。
- 不改变索引/检索算法、模型栈、数据库结构。
- 不把单次检索、缩略图请求这类短请求建模为任务；它们使用普通请求 loading 反馈。
- 不在本期把启动迁移移出启动关键路径，也不做启动闪屏；迁移仍然同步执行，记录耗时（见“已知缺口”）。
- 不改变 CLIP 推理锁的优先级策略。索引与搜索仍共享推理锁，但搜索侧要补齐 loading 反馈（见 §7.6）。
- 不提供任务历史持久化；引擎重启后未完成任务消失，启动自动扫描会重新创建索引任务。
- 不改变 MCP 只读能力，不新增 MCP 工具。

## 3. 方案对比与选择

| 方案 | 做法 | 取舍 |
| --- | --- | --- |
| A. 前端聚合 | 前端同时轮询三套状态，拼出一个活动面板 | 改动小；但 backfill/optimize/migrate 没有事件，阶段和控制仍分散，无法满足“任务/流水线”抽象 |
| B. 后端上报层 | 新增 TaskCenter 只做状态聚合，各模块继续自建线程和状态 | 有统一展示；但执行、控制、进度仍散落在三套代码里，属于“到处插代码” |
| C. 任务运行时 + Pipeline 重构 | TaskCenter 负责执行/排队/控制/事件；各业务把长流程改写为 Pipeline，进度只通过 TaskContext 上报 | 改动面最大；但能一次解决状态源、阶段、控制、排队、删除取消等问题，后续新增长任务只需定义 Pipeline |

**选择 C。** 用户明确要求从逻辑层抽象任务与流水线，而不是在现有状态上叠 UI。现有引擎内部只有桌面端一个客户端，MCP 只读，具备整体重构的条件。

## 4. 任务模型

### 4.1 核心概念

- **Task**：一次可被用户感知的长任务。拥有唯一 id、类型、主体、触发来源、状态、当前阶段、进度、控制能力。
- **Pipeline**：Task 内部的线性流水线，由有序的 **Stage** 组成，共享一个运行态对象（如 `IndexRun`）。
- **TaskCenter**：任务的注册、执行、串行分组、去重、控制、快照与事件中心。
- **TaskContext**：Pipeline/worker 唯一的进度与控制接口。业务代码不再自己维护状态或发进度事件。
- **领域状态**：模型是否就绪、VLM 运行时端口等“能力状态”仍由各 manager 维护；任务中心只负责“正在做什么”。两者职责分开，避免重复。

### 4.2 任务状态

```text
queued ──> running ──> succeeded
             │  ▲
             │  └── paused
             ▼
          canceling ──> canceled
             │
             └──> failed（异常）
```

- `queued`：任务已提交，等待同一串行组的前一个任务结束。
- `running`：正在执行。
- `paused`：已暂停。worker 停在 `checkpoint()`，保留当前阶段与进度。
- `canceling`：已请求取消，但正卡在不可中断调用（Spine 渲染、模型加载、单次推理）中。
- `succeeded` / `failed` / `canceled`：终态，不可再控制。

### 4.3 数据结构

```python
TaskSpec(
    kind: str,                 # index_scan / model_prepare / embedding_backfill /
                               # vlm_prepare / vlm_annotate
    subject_id: str | None,    # workspace id / model id
    subject_name: str | None,  # 展示用：素材库名、模型名
    trigger: str,              # startup / workspace_added / workspace_enabled /
                               # watcher / manual / model_ready
    serial_group: str | None,  # 同一组同一时刻只跑一个；None 表示并发执行
    dedupe_key: str | None,    # 同组内已排队任务的去重键
    can_pause: bool,           # 基础能力，阶段可覆盖
    can_cancel: bool,          # 基础能力，阶段可覆盖
    worker: Callable[[TaskContext], None],
)

TaskSnapshot(
    id, kind, subject_id, subject_name, trigger,
    state,                     # queued/running/paused/canceling/succeeded/failed/canceled
    phase,                     # 阶段 key，如 discover/process/finalize/download/load/
                               # start_runtime/annotate/flush/encode
    item,                      # 当前素材名/文件名，可为 None
    step,                      # 当前子步骤 key，如 parse/thumbnail/spine_render/embed/save
    done, total,               # total 可为 None（未知总量/不确定进度）
    failed,                    # 单项失败计数，不使任务失败
    error,                     # 致命错误（截断到 2000 字符）
    queued_at, started_at, phase_started_at, finished_at,
    can_pause, can_cancel, cancel_requested,
)
```

- 任务快照只包含展示所需信息：**不放完整路径**，`item` 使用素材 display name 或文件名。
- 文案本地化放在前端：后端只发稳定的 `kind/phase/step/trigger` key 和原始错误文本，前端统一映射中文，避免引擎 API 里散落界面文案。
- `can_pause` / `can_cancel` 是**当前阶段的实时能力**：Pipeline 进入阶段时调用 `task.set_controls(...)` 覆盖；快照总是反映当前能力。UI 据此显示/禁用按钮；对不支持的动作调用控制接口返回 `409 unsupported_action`。

### 4.4 阶段、进度与 ETA

- 进入一个 Stage 时设置 `phase` 与 `phase_started_at`，并清空 item/step、重置进度。
- `process` / `annotate` / `download` 等阶段有确定总量；`discover` / `load` / `finalize` / `start_runtime` / `flush` 为不确定进度。
- 前端按 `phase_started_at` 与 `done/total` 计算已用时间和 ETA；暂停或不确定进度时只显示已用时间。
- 进度更新节流：任务中心最多每 250ms 推送一次快照；状态/阶段变化与终态立即推送。
- 单项失败只累加 `failed`，任务继续；致命异常使任务进入 `failed`，保留当前阶段与进度。

### 4.5 控制与排队

`TaskContext` 提供三种控制原语，业务按调用形态选择：

| 方法 | 行为 | 用于 |
| --- | --- | --- |
| `checkpoint()` | 暂停时阻塞等待；取消时抛 `TaskCanceled` | 逐项循环、CPU/磁盘工作 |
| `poll()` | 不阻塞；暂停时抛 `TaskPaused`，取消时抛 `TaskCanceled` | HTTP 流、不能挂起的长读 |
| `wait_until_resumed()` | 阻塞到恢复；取消时抛 `TaskCanceled` | 下载关闭流后停靠 |

- **暂停/继续**：`pause()` 立即把任务置为 `paused`；`checkpoint()` 在下一个检查点阻塞。继续后恢复执行。
- **取消**：`cancel()` 置为 `canceling`（或排队任务直接 `canceled`）；worker 在下一次 `checkpoint()`/`poll()` 抛 `TaskCanceled`，退出后置为 `canceled`。
- **不可中断调用**：模型加载、单次 Spine 渲染、单次推理无法立即中断。请求取消后任务进入 `canceling`，UI 显示“正在停止…”，调用返回后在下一次检查点退出。
- **下载暂停**：下载循环每个 chunk 调用 `poll()`；命中暂停时关闭流、保留 `.part`，调用 `wait_until_resumed()` 停靠，恢复后重新发起 Range 请求。任务在请求暂停时立即显示 `paused`，不会挂在已建立的连接上等待超时。
- **目录发现的暂停/取消**：`discover_workspace` 的进度回调每扫描约 1000 个条目调用一次 `task.checkpoint()`；暂停会阻塞遍历，取消立即抛出。分类循环（atlas/JSON/图片）同样按固定条数检查。
- **同一素材库的重复扫描**：同组同 subject 已有运行中任务时，只排队**一个**后续扫描（保持现有行为，用于捕获扫描期间的文件变化）；已排队任务按 `dedupe_key` 合并。手动扫描、watchdog、添加/启用都走同一规则。
- **回填终止**：开始时记录缺失向量的资产总数作为 `total`；按 id 游标分批处理，已尝试但失败的资产不在一轮内重复尝试，只累加 `failed`。游标耗尽即结束任务，不因坏图/缺失缩略图无限循环；下次模型加载或手动触发可再次尝试。
- **排队**：`serial_group` 相同的任务串行。已有运行中任务时新任务进入 `queued`；`dedupe_key` 相同的已排队任务合并。索引扫描、VLM 标注、模型准备、向量回填各自一个组。
- **删除素材库**：先取消该 subject 的排队/运行任务并短暂等待（最多 5 秒），再删除库；Pipeline 在写库前检查取消与 workspace 是否存在，删除竞态导致的 FK 错误按取消处理。
- **关闭引擎**：TaskCenter 取消所有任务并 join（超时 10 秒）；VLM 运行时单独停止。

### 4.6 领域资源与任务的区别

- 任务有明确起止（下载、索引、标注）；领域资源是长期存在的状态（模型已就绪、VLM 运行时进程）。
- VLM 标注任务结束、失败或取消后，llama-server **保持常驻**，供下次标注复用；`POST /api/vlm/runtime/stop` 保留为释放 CPU/内存的资源操作，设置页在运行时 ready/loading 时提供“停止运行时”入口。
- 模型文件已安装的状态也属于领域资源，由 `ModelManager` 维护；是否正在加载/下载由任务表达。

## 5. TaskCenter 与 Pipeline

### 5.1 TaskCenter 职责

- `submit(spec) -> TaskHandle`：去重、排队或立即启动一个 daemon 线程。
- 串行组调度：一个组只有一个 active 任务；完成/失败/取消后启动下一个。
- 控制：`pause(task_id)`、`resume(task_id)`、`cancel(task_id)`、`cancel_subject(subject_id)`。
- 快照与事件：`GET /api/activity` 首次拉取；SSE `activity` 推送 `{active, recent}`。
- 最近记录：保留最近 20 个终态任务（完成/失败/取消），按结束时间倒序。
- 日志：任务开始、阶段变化、结束、失败写 `logs/engine.log`。

不做的事情：不认识业务类型、不直接操作数据库、不拼接界面文案。具体 worker 由各业务模块构建。

### 5.2 Pipeline 抽象

```python
@dataclass(frozen=True)
class Stage:
    key: str
    run: Callable[[RunState, TaskContext], None]

class Pipeline:
    def __init__(self, stages: Sequence[Stage]) -> None: ...
    def run(self, task: TaskContext, state: RunState) -> None:
        for stage in self.stages:
            task.checkpoint()
            task.enter_stage(stage.key)
            stage.run(state, task)
```

- 只支持线性流水线，不引入 DAG/工作流引擎；这是当前业务的真实形态，也最容易读懂。
- 每个业务定义自己的 `RunState` dataclass，在 Stage 之间传递数据（如发现结果、工作区、候选列表）。
- 单 Stage 的任务（如向量回填）也使用 Pipeline，保证阶段与进度行为一致。
- 禁止在 Pipeline 之外直接调用 `EventBus.publish` 上报进度；进度只有一个入口：`TaskContext`。

示例（索引）：

```python
class IndexPipeline:
    def run(self, task: TaskContext, workspace: Workspace) -> None:
        return Pipeline([
            Stage("discover", self._discover),
            Stage("process", self._process),
            Stage("finalize", self._finalize),
        ]).run(task, IndexRun(workspace=workspace))

    def _discover(self, run: IndexRun, task: TaskContext) -> None:
        run.assets = discover_workspace(
            Path(run.workspace.path),
            run.workspace.exclude_globs,
            on_progress=task.set_scanned,
        )

    def _process(self, run: IndexRun, task: TaskContext) -> None:
        task.set_total(len(run.assets))
        for asset in run.assets:
            task.checkpoint()
            task.set_item(asset.display_name)
            ...  # 每个子步骤更新 task.set_step(...)
            task.advance()
```

## 6. 任务目录

| kind | 串行组 | 阶段 | 进度 | 控制 | 触发 |
| --- | --- | --- | --- | --- | --- |
| `index_scan` | `index` | `discover` → `process` → `finalize` | 扫描文件数（不定量）→ 素材 done/total → 不定量 | 暂停/取消 | 启动、添加、启用、watchdog、手动 |
| `model_prepare` | `model_prepare` | `download`（步骤 `download/verify`）→ `load` | 字节 done/total；校验/加载不定量 | 下载阶段暂停/取消 | 启动检测、设置页下载/重试 |
| `embedding_backfill` | `embedding_backfill` | `encode` | 缺失向量的资产 done/total | 暂停/取消 | 模型加载完成后 |
| `vlm_prepare` | `vlm_prepare` | `download`（步骤 `download/verify`） | 字节 done/total；校验不定量 | 下载阶段暂停/取消 | 设置页下载/重试 |
| `vlm_annotate` | `vlm_annotate` | `start_runtime` → `annotate` → `flush` | 运行时不定量 → 候选 done/total → 不定量 | 暂停/取消 | 设置页开始标注 |

阶段内的 `step`：

- 索引 `process`：`parse`（解析/APNG/Spine）、`thumbnail`、`spine_render`、`embed`、`save`。
- 索引 `finalize`：`cleanup`、`optimize`。
- 模型/VLM 下载：`download` 阶段内 `item` 为文件名；校验时 `step=verify`，显示“校验文件”。
- 回填：`embed`。
- VLM 标注：`infer`、`caption_embed`。

## 7. 后端重构

### 7.1 新增

- `engine/assetfinder/core/tasks.py`
  - `TaskCenter`、`TaskContext`、`TaskSpec`、`TaskSnapshot`、`TaskState`、`TaskCanceled`、`Pipeline`、`Stage`。
  - 任务中心构造时注入 `EventBus` 与日志。
- `engine/assetfinder/api/activity.py`
  - `GET /api/activity`：`{active: [...], recent: [...]}`。
  - `POST /api/activity/{task_id}/pause|resume|cancel`。

### 7.2 索引

- `indexing/runner.py` 删除；由 `indexing/service.py` 替代，只负责：
  - `request_scan(workspace_id, trigger)`：构造 `IndexPipeline` 的 worker，提交到 TaskCenter；
  - `cancel_subject(workspace_id)`：取消该素材库的任务。
- `indexing/pipeline.py` 改写为 `IndexPipeline.run(task, workspace)`：
  - 拆为 `discover/process/finalize` 三个 Stage；
  - 每个资产的子步骤更新 `item/step`；
  - `finalize` 包含删除项清理、`vectors.optimize()`，用不定量阶段展示；
  - 不再维护 `IndexStatus`、不再发布 `index_progress`/`index_finished`；
  - 写库前检查 `task.cancel_requested` 与 workspace 是否仍存在；捕获删除竞态导致的 FK 错误并按取消处理。
- `indexing/scanner.py`：`discover_workspace(..., on_progress=None)`，`_walk_files` 每扫描约 1000 个条目回调一次（已扫描文件数/目录数）；回调只做轻量计数。
- `indexing/watcher.py`：调用 `IndexService.request_scan(workspace_id, trigger="watcher")`；保留 500ms 防抖。Windows 下从 `ReadDirectoryChangesW` 掩码移除 `FILE_NOTIFY_CHANGE_LAST_ACCESS`，否则索引读取源文件会被判定为修改并反复排队扫描。
- `api/index.py` 删除；`POST /api/workspaces/{id}/scan` 移到 `api/workspaces.py` 或保留在 service 调用处，提交任务并返回 `{started, task_id}`。
- `api/workspaces.py`：新增/启用后提交 `workspace_added` / `workspace_enabled` 扫描；删除前 `cancel_subject` 并等待。

### 7.3 语义模型

- `models/manager.py`：
  - 领域状态只保留 `missing/loading/ready/error` 与错误；删除 `downloaded/total/speed` 进度字段。
  - `prepare()`：根据“是否已安装”构建 `ModelPreparePipeline`（`download → load`，校验作为 download 阶段内的 `verify` 步骤），提交 `model_prepare` 任务；已安装时只有 `load` 阶段。
  - 模型加载完成后：标记领域状态 ready，提交 `embedding_backfill` 任务。
- `models/downloader.py`：
  - 下载循环使用 `TaskContext` 的暂停/取消语义；暂停时关闭流并保留 `.part`，继续后 Range 续传。
  - 校验作为 `download` 阶段内的 `verify` 步骤上报，不再停在“下载 100%”。
  - 复用给 CLIP 与 VLM，不复制下载逻辑。
- `embedding_backfill`：
  - 新增 `count_assets_without_embeddings()` 与按 id 游标的分页查询；开始时把缺失总数作为 `total`，分批处理直到游标耗尽，而不是固定 10,000 条后静默结束；
  - 本轮已尝试但失败的资产不重复尝试，只累加 `failed`；任务正常结束，后续加载/手动触发可再次尝试；
  - 每个资产更新 `item` 与进度；支持暂停/取消；
  - 与索引任务并发时共享 CLIP 推理锁，UI 会同时看到两个任务。

### 7.4 VLM

- `vlm/manager.py`：
  - 领域状态保留 `state`（模型文件）、`runtime`（stopped/loading/ready/error）、`port`、`error`；删除下载进度与标注进度字段。
  - `prepare()`：构建 `VlmPreparePipeline`（`download`，内含 `verify` 步骤），提交 `vlm_prepare` 任务。
  - `ensure_runtime()`/`wait_until_ready()` 保留，但由标注 Pipeline 在 `start_runtime` Stage 调用，并把等待循环改为可取消。
  - 标注任务结束/失败/取消后运行时保持常驻；`stop_runtime()` 仍通过 `POST /api/vlm/runtime/stop` 暴露，设置页提供“停止运行时”入口。
- `vlm/runner.py` 改为 `VlmAnnotatePipeline`：
  - `start_runtime`：启动 llama-server，等待 `/health`，item/step 显示“启动视觉模型”；该阶段 `can_pause=false`、`can_cancel=true`；
  - `annotate`：逐项推理、写库、caption 向量化，更新 item/step/进度；`can_pause=true`、`can_cancel=true`；
  - `flush`：批量写 caption 向量；`can_pause=false`；
  - 没有候选时返回 `started=false, reason=no_candidates`，不创建任务。
- `api/vlm.py`：保留开始下载、开始标注与 `POST /api/vlm/runtime/stop`；删除 pause/resume/stop 端点（改走任务控制）；`/api/vlm/status` 只返回领域状态。

### 7.5 API 与事件收敛

保留：

- `GET /api/activity`
- `POST /api/activity/{id}/pause|resume|cancel`
- `POST /api/workspaces`、`PATCH /api/workspaces/{id}`、`DELETE /api/workspaces/{id}`
- `POST /api/workspaces/{id}/scan`
- `POST /api/models/{id}/download`（开始/重试准备）
- `POST /api/vlm/download`（开始/重试准备）
- `POST /api/vlm/annotate`
- `POST /api/vlm/runtime/stop`（释放常驻运行时）
- `GET /api/models`、`GET /api/vlm/status`（仅领域状态）
- `GET /api/session`

删除：

- `GET /api/index/status`、`POST /api/index/pause`、`POST /api/index/resume`
- `POST /api/models/{id}/pause`、`POST /api/models/{id}/retry`
- `POST /api/vlm/download/pause`、`POST /api/vlm/download/retry`
- `POST /api/vlm/pause|resume|stop`
- SSE：`index_progress`、`index_finished`、`model_state`、`vlm_state`、`vlm_progress`

保留 SSE `asset_changed`（索引期间实时刷新搜索结果），新增 `activity`（完整 `{active, recent}` 快照，节流推送）。活动快照事件示例：

```json
{
  "active": [
    {
      "id": "tsk_8f2a",
      "kind": "index_scan",
      "subject_name": "shizi-animation",
      "trigger": "startup",
      "state": "running",
      "phase": "process",
      "item": "L_meimao_zhengchang",
      "step": "thumbnail",
      "done": 123,
      "total": 158545,
      "failed": 0,
      "error": null,
      "queued_at": 1797316195.2,
      "started_at": 1797316200.1,
      "phase_started_at": 1797316231.4,
      "finished_at": null,
      "can_pause": true,
      "can_cancel": true,
      "cancel_requested": false
    }
  ],
  "recent": []
}
```

### 7.6 检索侧的配套修正

- 搜索与索引共享 `ClipEmbedder._infer_lock`，索引期间文本/图片编码会排队。本期不改变锁策略，但前端必须补齐反馈：
  - `useSearch` 暴露 `isFetching`，搜索栏显示“搜索中…”；
  - 粘贴参考图上传/编码期间显示 loading 并禁用重复提交；
  - 这样“等待模型”不再看起来像卡死。

### 7.7 启动与迁移

- 启动迁移 `migrate_no_name_caption` 仍在 lifespan 中同步执行（在自动扫描之前），但记录耗时日志。
- 已知缺口：迁移发生在 UI 连上引擎之前，无法进入活动中心；如果未来大库迁移变慢，再单独设计启动页/后台迁移。本期文档与日志明确记录。

## 8. 前端设计

### 8.1 数据流

- 新增 `ActivityProvider`（`features/activity/`），在 App 根部只建立 **一条 SSE** 连接，并首次 `GET /api/activity`。
- 暴露：
  - `activity`：`{active, recent}`；
  - `dataVersion`：索引终态或 `asset_changed`（节流）时递增；
  - `runAction(taskId, action)`：暂停/继续/停止。
- App 用 `dataVersion` 触发搜索结果与素材库统计刷新；删除 `useIndexStatus`、`useEventStream` 在组件内的分散使用。
- 设置页的 `ModelPanel`/`VlmPanel` 继续轮询领域状态（是否就绪/运行时），进度与控制从活动上下文读取。

### 8.2 Header 常驻入口

Header 右侧、模型标签之前：

```text
AssetFinder  本地多模态素材检索        [◐ 正在索引 123/531]  [模型：已就绪]  [⚙]
```

- 有运行任务：spinner + 首个任务摘要（`正在索引 123/531`、`正在扫描目录 · 12.3 万文件`、`正在标注 5/2000`），多个任务显示 `2 个任务进行中`。
- 只有排队任务：`排队中 · 1`。
- 全部暂停：暂停图标 + `已暂停`。
- 空闲：`引擎空闲` 的弱化样式；最近有失败时加红点。
- 点击打开 `ActivityDrawer`。

### 8.3 活动抽屉

```text
┌ 引擎活动 ─────────────────────────────┐
│ 1 个进行中 · 1 个排队 · 最近 1 个失败   │
│                                        │
│ 进行中                                 │
│ ┌────────────────────────────────────┐ │
│ │ 索引素材库 · shizi-animation   运行中 │ │
│ │ 启动时增量扫描                      │ │
│ │ 处理素材 · 生成缩略图                │ │
│ │ L_meimao_zhengchang                 │ │
│ │ [██████░░░░] 123 / 158,545  23%     │ │
│ │ 已用 03:12 · 预计剩余 10:05 · 2 失败 │ │
│ │ [暂停] [停止]                       │ │
│ └────────────────────────────────────┘ │
│                                        │
│ 排队中                                 │
│ ┌────────────────────────────────────┐ │
│ │ 索引素材库 · public-preview   排队中  │ │
│ │ 等待前一个索引完成                   │ │
│ └────────────────────────────────────┘ │
│                                        │
│ 最近                                   │
│ ┌────────────────────────────────────┐ │
│ │ 准备语义模型 · 完成 · 用时 00:42     │ │
│ │ 视觉语义标注 · 失败 · 启动运行时超时  │ │
│ └────────────────────────────────────┘ │
└────────────────────────────────────────┘
```

- 阶段、步骤、状态、触发来源全部由前端标签表映射中文。
- 进入 `canceling` 时按钮显示“正在停止…”，禁用重复操作。
- 失败任务展示错误文本；最近记录保留最近 20 条终态。
- 空状态显示“引擎空闲，没有正在运行的任务”。

### 8.4 底部状态栏

- 只保留一行摘要，与控制入口同源：`正在索引 123/531 · 预计剩余 10 分钟` / `引擎空闲 · 上次索引 158,545 个素材`。
- 点击摘要也打开活动抽屉。
- 删除 `useIndexStatus` 与 `mergeIndexStatus`，不再单独订阅索引事件。

### 8.5 设置页

- `ModelPanel`：模型名、领域状态、大小、错误；若存在 `model_prepare` 任务，显示同一任务的进度与控制；按钮只负责“下载/重试”，暂停/继续走活动控制。
- `VlmPanel`：模型状态、运行时状态；`vlm_prepare` / `vlm_annotate` 任务进度从活动上下文读取；开始标注后自动打开/高亮活动抽屉。
- 无候选时保留 toast（带 `key` 去重）。

## 9. 测试策略

### 9.1 引擎

- `test_tasks.py`：
  - 生命周期：queued → running → succeeded；异常 → failed；取消 → canceled；
  - 暂停/继续阻塞与恢复；`poll()` 的非阻塞暂停/取消；`wait_until_resumed()`；
  - 串行组排队、去重、完成后启动下一个；运行中任务收到同 subject 请求时只排一个后续扫描；
  - `cancel_subject` 取消运行中与排队任务；
  - 动态 `can_pause/can_cancel` 随阶段变化；不支持的动作返回 409；
  - 最近记录上限与快照字段；
  - 事件节流与终态立即推送（用可注入时钟或直接断言最终快照）。
- `test_pipeline.py`：Stage 顺序、阶段进入、逐项进度、暂停/取消。
- 索引：discover 回调计数与暂停/取消；process 的 item/step；失败计数不中止；finalize；删除素材库取消任务且无 FK 错误。
- 模型：prepare 的 download/load 阶段与 verify 步骤；下载暂停后关闭流并续传；回填按游标结束、失败项不重复尝试并计入 `failed`；模型加载完成提交回填任务。
- VLM：准备阶段；`start_runtime → annotate → flush`；无候选不创建任务；运行时可取消；任务结束后运行时仍常驻，stop 端点可释放。
- API：`/api/activity` 快照、控制端点 404/409/200；旧端点已移除。

### 9.2 前端

- 纯函数测试：任务标题/阶段/状态/触发标签、时长/ETA、摘要选择。
- `ActivityDrawer` 渲染测试：进行中/排队/最近/失败/空状态、控制按钮显隐。
- Provider 使用假的 EventSource/fetch 验证初始快照与增量更新（如测试成本过高，至少覆盖纯函数与抽屉渲染）。

### 9.3 手工验收

1. 添加小样例库：Header 出现“正在扫描目录”，随后“正在索引 N/N”，抽屉阶段/当前素材/进度正确。
2. 索引中暂停/继续/停止；停止后任务进入最近记录。
3. 删除正在索引的素材库：任务取消，无 FK 错误，素材库消失。
4. 启动时模型加载：活动中心出现“准备语义模型 · 加载”，完成后自动出现“补算素材向量”（如有缺失）。
5. 下载语义模型：下载与校验（download 阶段内的 verify 步骤）→ 加载两个阶段可见；暂停后继续能断点续传。
6. VLM 开始标注：抽屉出现“启动视觉模型 → 标注”，关闭抽屉后 Header 仍显示进度。
7. 索引期间搜索：搜索栏显示“搜索中…”，粘贴图片有 loading，不显得卡死。
8. 真实大库（158,545 资产）：目录发现显示已扫描文件数；可随时停止；UI 无明显卡顿。

## 10. 风险与取舍

- **重构面大**：索引、模型、VLM 同时改动。缓解：按阶段实施，每阶段保持可运行；先落 TaskCenter/Pipeline 与测试，再逐个迁移。
- **控制竞态**：暂停/取消与任务完成、排队启动存在竞态。缓解：TaskCenter 内所有状态迁移在一把锁内完成；控制按 id 原子执行；无效状态返回 409。
- **不可中断调用**：模型加载/单次渲染/推理期间取消会延迟。缓解：显式 `canceling` 状态和“正在停止…”文案。
- **下载暂停行为**：必须保留 `.part` 与 Range 续传，避免长时间挂起 HTTP 流。测试覆盖。
- **事件风暴**：索引 15 万资产、下载每 64KB、VLM 每项都更新。缓解：TaskCenter 250ms 节流 + 终态/阶段强制推送；前端不逐条重渲染。
- **搜索仍会被索引拖慢**：共享推理锁不变；本期只补齐 loading 反馈，不调整优先级。若后续要求搜索优先，需要单独设计调度策略。
- **API 破坏性变更**：旧状态/控制端点与事件删除，桌面端与引擎必须同版本发布；MCP 只读不受影响。
- **启动阶段不可见**：迁移仍在 UI 之前同步执行；本期记录日志，后续如需启动页单独设计。
- **任务只在内存**：重启后历史丢失；自动扫描会重建索引任务。用户不需要持久化任务历史。

## 11. 实施阶段

1. **核心**：`core/tasks.py` + 测试；`api/activity.py`；活动事件契约。
2. **索引迁移**：IndexPipeline 三阶段、发现进度、子步骤、排队/取消、删除取消；移除旧索引状态/事件/接口；测试。
3. **模型迁移**：prepare（下载/校验/加载）、回填分页任务；领域状态收敛；测试。
4. **VLM 迁移**：prepare、标注流水线、运行时启动阶段；测试。
5. **前端**：ActivityProvider、Header 入口、抽屉、状态栏、设置页面板接入；搜索 loading；测试。
6. **清理与验收**：删除遗留代码/接口/事件；更新架构与开发文档；打包安装；大库手工验收。

## 12. 已做出的设计决定

- 后端只发 key 与原始数据，界面文案由前端统一映射。
- TaskCenter 负责执行、串行组、控制、快照与事件；业务模块只构建 Pipeline。
- 任务不持久化，最近 20 条终态保留在内存。
- 索引、模型准备、VLM 标注、向量回填各自一个串行组；不引入全局并发限制。
- 删除素材库先取消任务再删库；写库前检查取消与库存在。
- 单次检索/缩略图请求不算任务，用普通 loading。
- 启动迁移保持同步，列为已知缺口。
- `can_pause/can_cancel` 是阶段级实时能力，控制接口对不支持的动作返回 409。
- 目录发现每约 1000 个条目检查暂停/取消，发现阶段可暂停、可停止。
- 下载使用非阻塞 `poll()` + 关闭流/`.part` + Range 续传的暂停语义，不阻塞已建立的 HTTP 流。
- 同一素材库索引运行期间的新请求只排队一个后续扫描，已排队任务去重。
- 向量回填按游标分批结束；本轮失败项不重复尝试，只计入 `failed`。
- VLM 标注任务结束后 llama-server 保持常驻；运行时释放使用独立资源端点。
