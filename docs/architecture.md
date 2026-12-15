# AssetFinder 架构

## 1. 进程边界

```
Electron main ── spawn ──> Python 引擎（FastAPI / uvicorn）
     │                         │
     │                         ├── spawn ──> Spine Node 渲染服务
     │                         └── spawn ──> llama.cpp VLM（可选，标注时）
     │
     ├── 写 engine-runtime.json、托盘驻留
     ▼
React renderer ─── HTTP + SSE ──> 127.0.0.1:<random>

Codex / Claude Code ── stdio ──> assetfinder-mcp ── HTTP ──> 引擎
```

- **main**：窗口生命周期、选择空闲端口、生成随机 token、拉起/回收引擎、文件对话框、`shell.showItemInFolder`、托盘。打包后从 `resources/engine` 启动 PyInstaller 引擎，Spine 服务位于 `resources/spine-render`，VLM 运行时位于 `resources/vlm`，并优先使用 `resources/node`。
- **renderer**：所有数据通过引擎 HTTP API 获取；不直接读写文件系统。
- **engine**：扫描、解析、缩略图、向量、检索、模型下载、文件监听。可独立启动，便于 pytest/curl 调试。
- **assetfinder-mcp**：随应用分发的 Node stdio 桥，读取 `engine-runtime.json` 后调用引擎 HTTP API；只暴露只读工具 `search_assets`，不依赖 Electron API。
- 引擎只绑定回环地址；`/api/*` 全部校验 token（header 或 `?token=`）；CORS 放开源但不用 credentials，安全边界由回环 + 随机 token 构成。

## 2. 数据目录

由 `ASSETFINDER_DATA_DIR` 指定（Electron 用 `app.getPath("userData")`）：

| 路径 | 内容 |
| --- | --- |
| `assetfinder.db` | SQLite（WAL）：目录、资产、文件指纹、设置，以及 `asset_vectors` / `caption_vectors` 向量表（sqlite-vec） |
| `thumbnails/` | 256px WebP 卡片缩略图 |
| `previews/` | Spine 图集预览拼图 |
| `models/` | 下载的 CLIP 与 VLM 模型文件 |
| `tmp/` | 以图搜图临时上传与缩略图 |
| `logs/` | 引擎日志 |
| `engine-runtime.json` | 当前引擎 `baseUrl` / `token` / `pid`，供 MCP 桥发现；应用退出时删除 |

## 3. 存储职责

- **SQLite**：资产元数据、workspace 配置、文件级指纹、检索关键词与浏览分页；同时通过 sqlite-vec 的 `vec0` 虚表存储向量。`asset_vectors` 存图像向量，`caption_vectors` 存 VLM caption 文本向量，均为 512 维 cosine 距离，`workspace_id` 作为分区键，`kind` / `status` 作为可过滤元数据列。关键词匹配用 `LIKE`（数万条规模足够快，且规避中文 trigram 两字词问题）。
- **Spine 元数据**：只认 atlas 里显式的 `pma` 声明；没有声明时统一按非预乘处理，不读取 Cocos meta、也不做像素推断。详情页可手动切换。
- **Spine 缩略图**：Canvas 渲染使用三角形路径，覆盖 `MeshAttachment`。选帧遍历全部动画（名字用“包含”匹配 `idle/run/walk/fly`，支持 `L4idle`、`idle2H` 这类前缀/后缀），每个动画多点采样，setup pose 永远作为候选，最多 64 帧；用 160px 小图计算 alpha/包围盒，优先 `idle/run/walk/fly/setup` 且不透明度达到最大值 90% 的帧，否则取最大 alpha。结果写入 `render_alpha` / `render_max_alpha`，用于完整性评测。
- **文本字段**：索引期 caption 只保留素材类型与 Spine 结构名（动画/皮肤/插槽），**不拼文件名、目录名**；语义描述完全交给 VLM。文件名/路径只用于展示与定位，不参与召回。
- **一致性**：先写预览文件 → 单事务写 SQLite 元数据 → 单事务批量写入向量（先删旧向量再插入）→ 写 `embedding_version`。向量写入失败时不写 `embedding_version`；崩溃后的恢复依赖下次启动的增量扫描与 `embedding_version IS NULL` 补算，不维护额外的自愈表。升级到 sqlite-vec 后的首次启动会删除旧版向量存储目录、清空全部 `embedding_version`（清空标记，模型就绪后由补算执行）；旧目录删除失败会记录日志并在下次启动重试。

## 4. 索引数据流

```
workspace 新增/启用 → IndexService.request_scan → TaskCenter（串行组 index，按 workspace 去重）
          → Pipeline: discover → process → finalize
discover: discover_workspace（目录分类/Spine 聚合/排除规则/跳过符号链接；不打开普通图片）
process:  对比 asset_files → 未变化跳过 → 解析/缩略图/Spine 渲染/CLIP 向量 → 元数据写 SQLite + 向量按批（256 条）写 asset_vectors
finalize: 清理删除项（SQLite、向量、缩略图/预览文件） → 更新扫描时间
          → TaskContext 上报阶段/当前素材/进度；TaskCenter 节流推送 activity
```

- 索引是 `index_scan` 任务：发现阶段上报已扫描文件数，处理阶段上报素材 done/total、当前素材与子步骤（parse/thumbnail/spine_render/save/embed），收尾阶段显示 cleanup。
- 同一素材库同一时刻只跑一个扫描；运行期间的新请求只排队一个后续扫描，已排队任务按 workspace 去重。删除素材库先取消其任务、等待退出后再删库。
- 发现阶段每约 1000 个条目检查暂停/取消；APNG 只在新索引阶段判定，避免大目录发现阶段逐文件打开 PNG。
- watchdog 监听启用目录，500ms 防抖。Windows 下从 `ReadDirectoryChangesW` 掩码中移除 `FILE_NOTIFY_CHANGE_LAST_ACCESS`，否则索引读取源文件会被当成“修改”，导致每轮扫描后无限排队重扫。
- 删除只清理索引、缩略图、向量，绝不删除源文件。
- 引擎日志同时写入 `<数据目录>/logs/engine.log`（5MB 轮转，保留 3 份），安装版没有终端时用于排查。

### 4.1 任务与活动中心

引擎内所有长任务统一为 Task，多阶段流程用 Pipeline 表达：

- `TaskCenter`：任务执行、串行排队、去重、暂停/继续/取消、快照与 SSE 事件；终态最近 20 条保留在内存。
- `TaskContext`：业务唯一的上报/控制入口：`enter_stage`、`set_progress`、`set_item`、`set_step`、`add_failed`、`checkpoint`、`poll`、`wait_until_resumed`。
- `Pipeline` / `Stage`：线性阶段序列，阶段之间自动检查暂停/取消。
- 状态机：`queued → running ⇄ paused → succeeded/failed/canceled`；不可中断调用期间为 `canceling`，UI 显示“正在停止…”。
- `can_pause/can_cancel` 随阶段变化（例如模型加载阶段不可暂停），控制接口对不支持的动作返回 409。

任务目录：

| kind | 阶段 | 进度 | 控制 |
| --- | --- | --- | --- |
| `index_scan` | discover → process → finalize | 扫描文件数；素材 done/total | 暂停/取消 |
| `model_prepare` | download（含 verify 步骤）→ load | 字节；加载不定量 | 下载可暂停/取消 |
| `embedding_backfill` | encode | 缺失向量资产 done/total | 暂停/取消 |
| `vlm_prepare` | download（含 verify 步骤） | 字节 | 暂停/取消 |
| `vlm_annotate` | start_runtime → annotate → flush | 运行时不定量；候选 done/total | 暂停/取消 |

接口与事件：

- `GET /api/activity` → `{active: [...], recent: [...]}`。
- `POST /api/activity/{task_id}/pause|resume|cancel`。
- SSE 只保留 `activity`（完整快照，进度最多每 250ms 推送一次，状态/阶段/终态立即推送）与 `asset_changed`（索引期间实时刷新搜索结果）。
- 旧的 `/api/index/status`、索引 pause/resume、模型/VLM 的 pause/retry 端点与 `index_progress/index_finished/model_state/vlm_state/vlm_progress` 事件已删除。

桌面端：

- Header 常驻“引擎活动”入口：运行中显示 spinner + 当前任务摘要（含 ETA），空闲显示“引擎空闲”，最近失败有红点。
- 活动抽屉展示进行中/排队/最近任务：阶段、当前素材、进度、耗时、ETA、失败数、暂停/继续/停止；底部状态栏只保留一行摘要。
- 设置页的模型/VLM 面板只读取领域状态（是否就绪/运行时），进度与控制与活动中心同源。

## 5. 检索数据流

- 文本：CLIP 文本编码 → SQLite `asset_vectors` 的 `vec0` KNN 召回（默认 Top 200，分页时按 offset+limit 扩大）→ SQLite 水合并按当前资产元数据最终过滤 → 关键词命中加成/补充（命中词长度加权） → 排序分页。生产默认只匹配原始查询词与 VLM caption；拼音与字符 n-gram 查询扩展保留为诊断开关（`use_expansions` / `use_keyword_ngrams`），默认关闭——去掉文件名后扩展词会引入噪声（benchmark 已对比）。**文件名与路径不参与召回**，不再维护手写同义词表。
- 图片：搜索框直接粘贴剪贴板图片上传编码进内存缓存 → 图像向量检索；图文同时存在时 `0.65 * image + 0.35 * text`（“图文并重”为 0.5/0.5）。
- 空查询：SQLite 按 `indexed_at DESC` 分页浏览。
- 类型切换（全部 / 图片 / APNG / Spine）只过滤检索结果，不改变索引；`kind` 作为 `vec0` 元数据列下推到 KNN 查询，相似搜索从同一组 filters 读取。
- 已禁用 workspace 的资产永远不参与检索与总数。

### MCP 只读检索

- 第一版只暴露一个工具 `search_assets`，通过 stdio 桥转调 `POST /api/search`；参数为 `query`、`types`、`min_size`、`max_size`、`limit`。
- `types` 支持多选；`png/jpg/jpeg/webp` 归一化为 `image`。尺寸按像素长边 `max(width, height)` 闭区间过滤；未记录宽高的素材在设置边界时排除。
- 引擎 `POST /api/search` 增加 `filters.kinds` 与 `filters.min_size/max_size`，SQLite 路径精确过滤，语义路径从默认 Top 200 候选（分页时按 offset+limit 扩大）中按当前资产元数据过滤。
- 返回文本 JSON（类型、扩展名、绝对路径、宽高、caption、分数）与 256px WebP 缩略图 image content；不返回带 token 的 URL。
- 只读；应用退出后工具返回“AssetFinder 未运行”。

### 视觉语义标注（VLM）

- 可选离线标注：Qwen2.5-VL-3B-Instruct GGUF + llama.cpp，模型由设置页按需下载（约 2.7GB）。
- VLM 只在后台离线标注，不参与在线搜索；资产入队条件是 `status=ready` 且 `vlm_version` 为空/过期。
- 输入优先使用 Spine 渲染图、APNG 最佳帧、图片原图；统一裁掉透明边、铺浅灰底、放进 896px 正方形画布，小图会被放大（本库 846 个图片小于 256px）。APNG 取不透明像素最多的帧，而不是固定中间帧。
- 标注提示词只提供素材自身的结构名（动画名），**不提供文件名/目录名**；类别/风格输出会被约束到固定词表，过滤“未知/none”等噪声。
- 输出结构化 JSON（主体、类别、摆放、可供性、风格、颜色、场景、视角、caption、tags、confidence），写入 `meta.vlm` 和 `caption`。
- 置信度 ≥ 0.45 时把 placement/category/color/style 合并进 `meta.facets`，参与现有 facet 软加权；低置信度只保留 caption 关键词。
- 标注任务可暂停/继续/停止；资源重新索引时旧标注会失效并重新排队。
- 当前使用 caption 关键词与结构化 facet；caption 文本向量写入 SQLite 的 `caption_vectors`（`vec0` 表），但搜索默认 `caption_mode=off`，benchmark 显示当前 caption 向量会污染排序，待质量门槛通过后再启用。
- `caption_version` 迁移会一次性清理依赖文件名/目录名的旧 caption 与旧 VLM 标注；升级后需要重新标注。

### 网格悬停预览

- 网格默认只加载静态 WebP 缩略图，并用 `contain` 完整显示素材；APNG / Spine 卡片悬停 300ms 后按需加载动画，移开立即卸载。
- APNG 缩略图取中间帧；悬停时直接播放原始 APNG。Spine 复用内嵌 3.8 播放器，同一时刻只保留一个预览实例，离开时停止渲染并释放 WebGL 上下文。
- Spine 播放器不写死 viewport，按动画实际包围盒自动缩放，避免大尺寸或偏移的骨架显示不全。
- Spine 默认非预乘（除非 atlas 明确声明 `pma: true`）；详情页提供“预乘 Alpha”开关，遇到发亮/发暗异常可手动切换。
- 实测（3528 素材、266×150 卡片）：悬停后合计约 350ms 出现动画（含 300ms 防误触延迟），热加载 14ms，悬停播放 57fps、无超过 50ms 的长任务。

## 6. MCP 与托盘生命周期

- 引擎就绪后，Electron main 原子写入 `<userData>/engine-runtime.json`（`baseUrl`、`token`、`pid`、版本、启动时间），权限尽力设为 `0600`。
- MCP 桥每次工具调用前重新读取运行时文件；应用重启换端口/token 后无需重启客户端。
- 点击窗口关闭按钮只隐藏窗口并释放前台焦点；引擎、MCP 桥、Spine 服务与 VLM 继续运行。首次关闭发一次系统通知。
- 托盘菜单“显示主窗口”恢复窗口；“退出”置 `isQuitting` 后 `app.quit()`。`second-instance` 与 macOS `activate` 也走同一恢复逻辑。
- 真正退出时：停止引擎进程树（Windows 用 `taskkill /T /F`，避免 `uv` 包装进程留下孤儿）→ 删除 `engine-runtime.json` → 销毁托盘 → 退出。
- 引擎或应用异常退出留下的旧运行时文件不会造成错误数据；桥连接失败时返回可行动的未运行提示。

## 7. 错误处理

- API 错误统一 `{"code": str, "message": str}`。
- 单资产解析失败记录 `status="error"` 与错误文本，不中断整批；对应任务的 `failed` 计数累加，活动中心展示失败数量。
- 任务级异常使任务进入 `failed` 并保留错误文本与当前阶段；最近 20 条终态记录可在“引擎活动”中查看，完整堆栈写入引擎日志。
- 模型缺失/损坏时语义检索关闭，关键词与浏览保持可用；UI 展示可行动的下载提示。
- 删除素材库会先取消对应任务并等待退出，避免扫描继续写库触发外键错误。
- 所有路径在读取前 `resolve()` 并校验位于已登记的 workspace 或缓存目录内。