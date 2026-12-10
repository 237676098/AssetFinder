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
| `assetfinder.db` | SQLite（WAL）：目录、资产、文件指纹、设置 |
| `lance/` | LanceDB 向量表 |
| `thumbnails/` | 256px WebP 卡片缩略图 |
| `previews/` | Spine 图集预览拼图 |
| `models/` | 下载的 CLIP 与 VLM 模型文件 |
| `tmp/` | 以图搜图临时上传与缩略图 |
| `logs/` | 引擎日志 |
| `engine-runtime.json` | 当前引擎 `baseUrl` / `token` / `pid`，供 MCP 桥发现；应用退出时删除 |

## 3. 存储职责

- **SQLite**：资产元数据、workspace 配置、文件级指纹、检索关键词与浏览分页。关键词匹配用 `LIKE`（数万条规模足够快，且规避中文 trigram 两字词问题）。
- **LanceDB**：`assets` 表存图像向量；`captions` 表存 VLM caption 文本向量；标量过滤均下推到 LanceDB。
- **Spine 元数据**：只认 atlas 里显式的 `pma` 声明；没有声明时统一按非预乘处理，不读取 Cocos meta、也不做像素推断。详情页可手动切换。
- **Spine 缩略图**：Canvas 渲染使用三角形路径，覆盖 `MeshAttachment`。选帧遍历全部动画（名字用“包含”匹配 `idle/run/walk/fly`，支持 `L4idle`、`idle2H` 这类前缀/后缀），每个动画多点采样，setup pose 永远作为候选，最多 64 帧；用 160px 小图计算 alpha/包围盒，优先 `idle/run/walk/fly/setup` 且不透明度达到最大值 90% 的帧，否则取最大 alpha。结果写入 `render_alpha` / `render_max_alpha`，用于完整性评测。
- **文本字段**：索引期 caption 只保留素材类型与 Spine 结构名（动画/皮肤/插槽），**不拼文件名、目录名**；语义描述完全交给 VLM。文件名/路径只用于展示与定位，不参与召回。
- **一致性**：先写预览文件 → 单事务写 SQLite → 写 LanceDB。LanceDB 失败则回滚 SQLite 行；崩溃后的恢复依赖下次启动的增量扫描与 `embedding_version IS NULL` 补算。

## 4. 索引数据流

```
workspace → discover_workspace（分类/Spine 聚合/排除规则/跳过符号链接）
          → 对比 asset_files 的 (path,size,mtime)
          → 未变化跳过
          → 解析（APNG / Spine JSON / atlas / skel 版本）
          → 缩略图与预览
          → CLIP 图像向量（模型就绪时）
          → SQLite + LanceDB
          → SSE 进度
```

- 单后台线程 + 队列，避免与搜索争抢 CPU；同一时刻只跑一个扫描，期间新请求记为 pending。
- 删除只清理索引、缩略图、向量，绝不删除源文件。
- watchdog 监听启用目录，500ms 防抖合并为一次增量扫描。

## 5. 检索数据流

- 文本：CLIP 文本编码 → LanceDB 图像表召回 → SQLite 水合 → 关键词命中加成/补充（命中词长度加权） → 排序分页。生产默认只匹配原始查询词与 VLM caption；拼音与字符 n-gram 查询扩展保留为诊断开关（`use_expansions` / `use_keyword_ngrams`），默认关闭——去掉文件名后扩展词会引入噪声（benchmark 已对比）。**文件名与路径不参与召回**，不再维护手写同义词表。
- 图片：搜索框直接粘贴剪贴板图片上传编码进内存缓存 → 图像向量检索；图文同时存在时 `0.65 * image + 0.35 * text`（“图文并重”为 0.5/0.5）。
- 空查询：SQLite 按 `indexed_at DESC` 分页浏览。
- 类型切换（全部 / 图片 / APNG / Spine）只过滤检索结果，不改变索引；普通搜索把 `kind` 下推到 LanceDB，相似搜索从同一组 filters 读取。
- 已禁用 workspace 的资产永远不参与检索与总数。

### MCP 只读检索

- 第一版只暴露一个工具 `search_assets`，通过 stdio 桥转调 `POST /api/search`；参数为 `query`、`types`、`min_size`、`max_size`、`limit`。
- `types` 支持多选；`png/jpg/jpeg/webp` 归一化为 `image`。尺寸按像素长边 `max(width, height)` 闭区间过滤；未记录宽高的素材在设置边界时排除。
- 引擎 `POST /api/search` 增加 `filters.kinds` 与 `filters.min_size/max_size`，SQLite 路径精确过滤，语义路径从 Top 200 候选中过滤；不修改 LanceDB 表结构。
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
- 当前使用 caption 关键词与结构化 facet；caption 文本向量保留在独立 LanceDB `captions` 表，但搜索默认 `caption_mode=off`，benchmark 显示当前 caption 向量会污染排序，待质量门槛通过后再启用。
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
- 单资产解析失败记录 `status="error"` 与错误文本，不中断整批。
- 模型缺失/损坏时语义检索关闭，关键词与浏览保持可用；UI 展示可行动的下载提示。
- 所有路径在读取前 `resolve()` 并校验位于已登记的 workspace 或缓存目录内。