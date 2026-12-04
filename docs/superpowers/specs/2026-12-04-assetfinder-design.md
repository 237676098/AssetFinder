# AssetFinder 设计文档

日期：2026-12-04
状态：待审批
依据：`docs/需求文档和技术方案.md`

## 1. 意图与目标

为游戏/动画/UI 团队做一个**完全本地离线**的桌面素材检索器。用户把若干素材目录交给它，它自动索引 PNG/JPEG/WebP/APNG 与 Spine 资产，用户用中文自然语言或一张参考图就能找回想要的素材。

核心目标：

- 本地运行，素材不出机器；模型下载完成后可完全断网工作。
- 中文自然语言检索（如“可以贴到墙上的东西”“发光的按钮”），毫秒级返回。
- **以图搜图**：拖入、粘贴或选择一张图，找出视觉相似的本地素材；也可与文字条件一起检索。
- 正确聚合 Spine 资产，避免把图集贴图当散图索引。
- 启动增量同步 + 运行期实时监听，索引状态可见、可暂停。
- 模型缺失时降级为“元数据/关键词检索”，不阻塞基础使用。

## 2. 非目标（本期不做）

- VLM 自动描述生成（QWen2.5-VL 等）。预留描述来源边界，二期接入。
- Spine `.skel` 二进制的完整反序列化与动画运行时播放；本期解析版本号与文件名/图集信息，动画列表只对 `.json` 格式完整支持。
- 云同步、账号体系、多人共享。
- 已签名安装包与 PyInstaller 侧车打包（本期提供可运行的开发环境与 `electron-builder` 配置骨架，发版打包列为后续里程碑）。
- 视频、3D 模型、音频素材。

失败标准（anti-goals）：任何素材内容上传云端；删除源目录文件；每次启动全量重算；索引时卡住搜索界面。

## 3. 约束

- 开发机：Windows 10，Node 22 + pnpm，uv/Python 3.11，RTX 2080 Ti。
- 跨平台目标：Windows/macOS/Linux。代码避免平台特有路径处理，路径统一由 Python `pathlib` 处理。
- 最终用户机器可能无 GPU：默认 CPU 推理，保留 CUDA 可选依赖。
- 离线优先：除“下载模型”外，运行时不得依赖外网。
- 遵循项目 CLAUDE.md：先基建与规范文档，再功能；不造轮子；一个文件别塞太多逻辑；目录分类清晰；可读性优先。

## 4. 方案选择

### A. Electron + React/TS + Python 侧车（选中）

界面用 Electron + React + Vite；索引、模型、文件监听放在独立 Python 进程；两者通过仅绑定 `127.0.0.1` 的 HTTP + SSE 通信。

- 优点：AI 生态（PyTorch、Pillow、LanceDB、watchdog）最成熟；不需要 Rust 编译；`electron-vite` 与 `electron-builder` 是成熟轮子；引擎可单独启动，便于 curl/pytest 调试。
- 代价：双运行时、安装包较大。模型文件本来就有数百 MB，壳体积不是主要成本。

### B. Tauri 2 + React/TS + Python 侧车

文档首选。壳更小、内存更低；但需要 Rust 编译与侧车打包，调试链路更长。本期不选，保留为后续“仅换壳”的选项，因为引擎 API 不变。

### C. 纯 Python + PySide6

单运行时最简单；但 UI 和动效预览生态弱，偏离文档的 Web 技术栈。

**决定**：采用 A。后续若要缩小壳体积，只替换 Electron 层，不改引擎契约。

## 5. 总体架构

```
┌────────────────────────────── Electron ──────────────────────────────┐
│ main: 窗口 / 生命周期 / 拉起引擎 / 文件对话框 / 资源管理器定位          │
│ preload: 暴露少量 window.assetfinder API（引擎地址、token、对话框）     │
│ renderer: React + Ant Design + Vite，通过 HTTP/SSE 访问引擎            │
└──────────────────────────────────┬───────────────────────────────────┘
                                   │ 127.0.0.1:random + X-AssetFinder-Token
┌──────────────────────────────────▼───────────────────────────────────┐
│ Python 引擎（FastAPI + uvicorn）                                      │
│  ├─ workspaces / assets / settings API                               │
│  ├─ 索引流水线（扫描→解析→缩略图→向量→落库）                          │
│  ├─ 文件监听 watchdog + 防抖合并                                       │
│  ├─ 模型管理（下载/校验/加载）                                        │
│  ├─ 检索（CLIP 文/图向量 + 关键词混合）                                │
│  └─ SSE 事件流                                                        │
└───────┬───────────────┬──────────────┬───────────────────────────────┘
        │               │              │
    SQLite(WAL)     LanceDB        thumbnails/ + models/
  元数据/配置/指纹   向量索引        本地缓存
```

### 5.1 进程与通信

- Electron main 在启动时选择一个随机空闲端口，生成 32 字节随机 token，以环境变量传给引擎：`ASSETFINDER_DATA_DIR`、`ASSETFINDER_PORT`、`ASSETFINDER_TOKEN`。
- 引擎只监听 `127.0.0.1`。所有 `/api/*` 请求必须带 `X-AssetFinder-Token` 头；图片/预览端点因 `<img>` 无法带头，允许 `?token=` 查询参数。`EventSource` 同样无法带头，因此 `/api/events` 也接受 `?token=`。
- 允许跨源：FastAPI CORS `allow_origins=["*"]` 且不启用 credentials，覆盖 Vite dev server、`file://`（origin 为 `null`）与 OPTIONS 预检。安全边界由回环绑定 + 每次启动随机 token 保证，放在 URL 里的 token 只在本机内存与请求日志边界内可见。
- 开发期 main 通过 `uv run --project engine python -m assetfinder` 启动引擎；生产期由 PyInstaller 产物启动（后续）。
- 引擎退出时 main 负责回收；main 关闭时先请求引擎优雅退出。

为什么用 HTTP 而不是 Electron IPC：引擎可独立运行与测试；渲染层可直接用 `fetch`/`EventSource` 获取进度和多图预览；main 保持轻薄。

### 5.2 数据目录

由 Electron `app.getPath('userData')` 决定，传给引擎：

```
<userData>/
  assetfinder.db          SQLite（WAL）
  lance/                  LanceDB 数据
  thumbnails/             卡片缩略图（256px WebP）
  previews/               Spine 预览拼图
  models/clip-cn-vit-b-16/clip_cn_vit-b-16.pt
  tmp/                    以图搜图的临时上传（启动时清理）
  logs/
```

## 6. 数据模型

### 6.1 SQLite

```sql
workspaces(
  id TEXT PRIMARY KEY,
  path TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  exclude_globs TEXT NOT NULL DEFAULT '[]',
  created_at REAL NOT NULL,
  last_scan_at REAL
)

assets(
  id TEXT PRIMARY KEY,             -- sha1(workspace_id + '\0' + primary_path)
  workspace_id TEXT NOT NULL,
  kind TEXT NOT NULL,              -- image | apng | spine
  primary_path TEXT NOT NULL,      -- Spine 为 .json/.skel
  related_paths TEXT NOT NULL,     -- JSON 数组
  display_name TEXT NOT NULL,
  status TEXT NOT NULL,            -- ready | incomplete | error
  fingerprint TEXT NOT NULL,
  caption TEXT NOT NULL,           -- 拼装出的检索文本（文件名/路径/动画名/类型词）
  thumbnail_key TEXT,
  preview_key TEXT,
  width INTEGER, height INTEGER, size_bytes INTEGER, mtime REAL,
  meta TEXT NOT NULL DEFAULT '{}', -- 动画名、皮肤、槽位、帧数、Spine 版本等
  embedding_version TEXT,          -- NULL 表示待向量化
  indexed_at REAL NOT NULL,
  error TEXT,
  FOREIGN KEY(workspace_id) REFERENCES workspaces(id) ON DELETE CASCADE
)

asset_files(
  asset_id TEXT NOT NULL,
  path TEXT NOT NULL,
  size INTEGER NOT NULL,
  mtime REAL NOT NULL,
  hash TEXT,                       -- xxhash64，惰性计算
  PRIMARY KEY(asset_id, path),
  FOREIGN KEY(asset_id) REFERENCES assets(id) ON DELETE CASCADE
)

settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)
```

关键词检索用 `assets.caption || display_name || primary_path` 的 `LIKE '%q%'`（几万条规模下 < 20ms）。不引入 FTS5：中文两字词在 trigram 下不可用，LIKE 更简单可靠。

### 6.2 LanceDB

单表 `assets`：

| 列 | 类型 | 说明 |
| --- | --- | --- |
| `asset_id` | string | 主键，与 SQLite 对应 |
| `workspace_id` | string | 过滤 |
| `kind` | string | 过滤 |
| `status` | string | 过滤 |
| `vector` | fixed_size_list<float32>[512] | Chinese-CLIP 图像向量，L2 归一化 |

距离度量 cosine，`score = 1 - distance`。只有能生成前景图（图片本身、APNG 首帧、Spine 图集裁剪）的资产才写向量；其余仅关键词可搜。

### 6.3 一致性

- 每完成一个资产：先写缩略图/预览文件，再在一个 SQLite 事务内写 `assets` + `asset_files`，最后写 LanceDB（先删同 id 再 add）。LanceDB 失败时删除 SQLite 行，避免“有记录无向量”的静默错位。
- 启动扫描以指纹为准：库里缺失的资产重新入队；已删除文件的资产清理记录、向量、缩略图。
- 崩溃恢复不需要持久化任务队列：下次启动的增量扫描会发现未落库的资产并重做。已落库但 `embedding_version IS NULL` 的资产在模型就绪后补向量。

## 7. 素材发现与解析

### 7.1 扫描

- workspace 路径不允许互相嵌套或包含（添加时校验，给出明确错误）。这避免同一文件被两个 workspace 重复索引，也让删除归属和统计口径保持唯一。父子目录需要分开管理时，应添加更上层的公共目录。
- 禁用 workspace 只停止扫描与监听，保留已有索引；其资产不参与搜索与状态栏总数（侧栏灰显并标注“已禁用”），重新启用后再增量同步。
- 递归遍历启用的 workspace，跳过隐藏目录、`.git`、`node_modules`、缓存目录、用户自定义 glob。
- 分类：`.png/.jpg/.jpeg/.webp` → 图片；`.apng` 或以 PNG 块 `acTL` 标记的 `.png` → APNG；`.json/.skel + .atlas + 图集 png` → Spine。
- Spine 聚合：同一目录下，基名相同的 `X.json`（校验含 `skeleton`/`animations` 字段）或 `X.skel`，加上 `X.atlas`，再通过 atlas 的 page 名解析出实际图集 PNG。缺少 atlas 或图集时仍生成资产，`status=incomplete`。属于 Spine 资产的 PNG 不再作为独立图片索引。同一基名同时存在 `.json` 与 `.skel` 时以 `.json` 为 `primary_path`，`.skel` 仅作为关联文件。只有 `.atlas` + PNG、没有骨架文件的目录不视为资产（可作为普通图片索引图集页）。不同基名的骨架共享同一 atlas 的情况本期不支持，各自按 `incomplete` 处理。
- 指纹：每个相关文件记录 `(path, size, mtime, hash)`。启动时先比较 `size + mtime`；变化或首次出现才计算 xxhash64。资产组合指纹 = 排序后的文件条目哈希。变化才重解析、重向量化。

### 7.2 缩略图与预览

- 图片：Pillow 等比缩放到 256×256 内，透明底 RGBA，存 WebP。
- APNG：读取帧数、每帧时长、循环次数；取第一/中间/最后一帧拼成 3 格横条缩略图。详情页直接播放原始 APNG（Chromium 原生支持）。
- Spine：解析 `.atlas` 文本，读取 page 指向的 PNG，裁出面积最大的若干 region（处理 rotate 标志），拼成预览图；缩略图取最大 region 置于 256 透明画布。atlas 解析失败时退化为图集首页缩放。
- `.skel`：首部是长度前缀的版本字符串，读取版本号写入 meta；不解析动画列表，caption 标注“Spine 二进制骨架（版本 X）”。用合成夹具验证该前缀假设；真实文件若读不出可打印版本，则记为“版本未知”，不影响资产成立。
- Spine `.json` 解析器按通用字段读取（`skeleton.version`、`animations`、`skins`、`slots`），兼容 3.8–4.2 的常见导出结构；本期用合成夹具覆盖字段差异，不依赖用户提供真实素材。动画列表以 JSON 中存在的键为准，不做运行时语义校验。

### 7.3 Caption（不含 VLM）

由确定性信息拼装，供关键词检索与详情展示：

- 文件名拆词（分隔符、camelCase）、相对目录、类型中文词（静态图片/动态图/Spine 动画）。
- Spine 的动画名、skin 名、slot 名（`.json` 格式）。
- APNG 的“多帧动效”、帧数。
- 例如：`静态图片 wall_poster 墙面 海报 装饰 可贴墙 ui/decoration wall poster`。

这部分不进入向量，只进入关键词匹配。语义向量来自图像本身，避免低质文本污染 CLIP 空间。

## 8. 模型管理

### 8.1 模型与运行方式

- 模型：**Chinese-CLIP ViT-B/16**（`OFA-Sys/chinese-clip-vit-base-patch16` 的 `clip_cn_vit-b-16.pt`，约 753MB）。
- 同时提供中文文本编码与图像编码，满足文搜图与以图搜图，不需要第二个文本 embedding 模型。
- 运行库：`cn-clip` PyPI 包（内含模型加载、预处理、分词）；PyTorch 默认 CPU 轮子，预留 CUDA 可选 extra。
- 向量维度 512，图文空间对齐；中英文混合查询由模型自身支持。

### 8.2 清单与下载

引擎内置 `model_manifest.json`：

```json
{
  "id": "clip-cn-vit-b-16",
  "name": "Chinese-CLIP ViT-B/16",
  "version": "1.0.0",
  "files": [{
    "name": "clip_cn_vit-b-16.pt",
    "size": 753196934,
    "sha256": "5997ef32c50de18f3ac06eb5d746c324a639053c3bed8f2986f97ebb22b2ecde",
    "urls": [
      "https://huggingface.co/OFA-Sys/chinese-clip-vit-base-patch16/resolve/main/clip_cn_vit-b-16.pt",
      "https://hf-mirror.com/OFA-Sys/chinese-clip-vit-base-patch16/resolve/main/clip_cn_vit-b-16.pt"
    ]
  }]
}
```

- 下载到 `<file>.part`，HTTP Range 断点续传；失败自动切下一个镜像。
- 完成后校验 SHA256，原子重命名；写 `settings.model.<id>` 状态。
- 下载器支持暂停/继续/重试；进度通过 SSE `model_progress` 推送（bytes、总量、速度、当前镜像）。
- 已存在且 SHA 匹配则直接就绪；不匹配重新下载。

### 8.3 加载与降级

- 模型文件就绪后，在后台线程惰性加载（torch 导入与权重加载可能耗时数秒），状态 `loading → ready`。
- 未就绪时：扫描、缩略图、关键词浏览全部可用；语义搜索返回 `semantic_unavailable` 提示，UI 引导下载。
- 模型就绪后：后台补算 `embedding_version IS NULL` 的资产向量，不阻塞搜索。

## 9. 索引流水线

单后台工作线程 + 队列，避免与搜索争抢 CPU：

1. 扫描任务产出资产候选（含指纹）。
2. 与库中记录比对，生成 `add / update / delete` 工作项；删除项立即清理记录、向量、缩略图。
3. 工作项按批（每批 8 个）处理：解析 → 缩略图 → 图像向量 → 落库。
4. 每批完成发 SSE `index_progress`；支持暂停（处理完当前资产后停）与继续。
5. 实时监听（可开关）：watchdog 监听启用目录，500ms 防抖合并同路径事件，重扫该路径所在目录，避免美术批量导出触发风暴。

资源控制：同一时间只有一个索引任务；模型推理串行；缩略图解析串行。简单优先，几万素材的首次索引耗时可接受。

## 10. 检索

### 10.1 文本检索

1. 查询文本用 CLIP 文本编码器编码（中英混合）。
2. LanceDB cosine 检索，取候选（默认 200），按 workspace/kind/status 过滤。
3. 关键词命中：对候选计算 LIKE 命中；命中则 `score = min(1, score + 0.1)`。另将关键词直接命中但语义分低的资产补入（最多 30 条，分数 0.3），保证文件名精确搜索可用。
4. 默认返回前 100，按分数排序；同分按 mtime 倒序。响应带 `total` 与游标式 `offset`，前端滚动到底自动加载下一页（每页 100），直到取满或 `total` 用尽。

空查询时按 `indexed_at DESC` 从 SQLite 分页浏览（不走 LanceDB），支持同样的类型/目录筛选；`total` 为满足筛选条件的资产总数。结果网格采用窗口化渲染，支持数千条平顺滚动。

### 10.2 以图搜图

1. 渲染层通过按钮选择文件、拖放或粘贴获得图片（`File`/`arrayBuffer`），POST multipart 到 `/api/search/image`。
2. 引擎在 `tmp/` 保存上传图，生成 64px 预览，用 CLIP 图像编码器算向量，缓存 1 小时，返回 `image_query_id` 与预览 URL。
3. `/api/search` 带 `image_query_id` 时执行图搜图；若同时有文本，向量为归一化后的 `0.65 * image + 0.35 * text`（UI 提供“以图为主/图文并重”两档，默认以图为主）。
4. 支持“用这张素材搜相似”：详情页按钮直接把该素材的向量作为查询（无需上传），调用 `/api/assets/{id}/similar`。
5. 临时上传与缓存定期清理。

### 10.3 过滤

- `kind`: all/image/apng/spine
- `workspace_id`（默认排除已禁用 workspace 的资产）
- `only_ready`: 仅可用资产
- 排序：相关度 / 最近索引

## 11. API 契约

所有响应 JSON；错误统一 `{code, message}`。

```
GET    /api/session                     -> {version, model: {status, progress}, semantic_ready}
GET    /api/workspaces                  -> 列表（含统计）
POST   /api/workspaces                  {path, name?}
PATCH  /api/workspaces/{id}             {enabled?, exclude_globs?}
DELETE /api/workspaces/{id}
POST   /api/workspaces/{id}/scan        触发增量扫描
GET    /api/workspaces/{id}/stats

GET    /api/assets/{id}
GET    /api/assets/{id}/thumb?token=    WebP
GET    /api/assets/{id}/preview?token=  原图 / APNG / Spine 预览拼图
GET    /api/assets/{id}/similar         以该资产向量检索

POST   /api/search                      {query?, image_query_id?, weights?, filters, limit?, offset?}
                                        -> {items, total, offset, limit, semantic: bool}
POST   /api/search/image                multipart -> {image_query_id, thumb_url}

GET    /api/models                      -> 模型清单与本地状态
POST   /api/models/{id}/download
POST   /api/models/{id}/pause
POST   /api/models/{id}/retry

GET    /api/index/status                -> {running, paused, workspace_id, done, total}
POST   /api/index/pause
POST   /api/index/resume

GET    /api/settings
PATCH  /api/settings                    {watch_enabled?, ...}
GET    /api/events                      SSE
```

SSE 事件：`scan_progress`、`index_progress`、`asset_changed`、`model_progress`、`model_state`、`workspace_stats`、`error`。

### 11.1 Electron 暴露

preload 提供：

```ts
window.assetfinder = {
  engine: { baseUrl: string; token: string },
  pickFolder(): Promise<string | null>,
  pickImage(): Promise<{ name: string; bytes: ArrayBuffer } | null>,
  revealPath(path: string): Promise<void>,
  platform: string
}
```

`revealPath` 由 main 调 `shell.showItemInFolder`；其余文件操作都走引擎。

## 12. 界面

单窗口，深/浅色跟随系统，Ant Design 5。

```
┌───────────────────────────────────────────────────────────────┐
│ 搜索框 [文/图]  [类型▾] [目录▾] [仅可用]       模型状态 ●      │
├──────────────┬────────────────────────────────────────────────┤
│ 素材库        │  结果网格（缩略图 + 名称 + 类型角标 + 目录）    │
│  □ 全部       │                                                │
│  □ ui         │                                                │
│  □ scene      │                                                │
│  + 添加目录   │                                                │
│              │                                                │
│ 排除规则      │                                                │
├──────────────┴────────────────────────────────────────────────┤
│ 索引 12/148 · 暂停/继续        共 3,204 个资产 · 8 个不完整     │
└───────────────────────────────────────────────────────────────┘
```

- 搜索框：250ms 防抖；回车立即；输入后网格动态刷新。
- 以图搜图：搜索框右侧按钮 + 窗口级拖放 + 粘贴；选中图片后显示缩略 chip，可移除；“以图为主/图文并重”切换。
- 结果卡片：缩略图、文件名、类型角标（PNG/APNG/SPINE）、目录、状态角标（不完整）。
- 详情抽屉：大图/APNG 播放/Spine 预览 + 动画名列表、尺寸、大小、路径、关联文件、指纹；“定位文件”“复制路径”“搜相似”。
- 设置抽屉：排除规则、实时监听开关、模型下载/暂停/重试、数据目录展示。
- 底部状态栏：索引进度、暂停/继续、资产总数、错误数。
- 空状态：未添加目录时引导添加；模型未下载时提示但允许浏览。

## 13. 代码组织

```
docs/
  architecture.md          # 架构与数据流（由设计文档拆分/落地版）
  conventions.md           # 编码、目录、命名、错误处理、提交规范
  development.md           # 环境、启动、调试、测试、模型准备
  superpowers/specs/       # 设计文档
desktop/
  package.json
  electron.vite.config.ts
  src/main/                # index.ts, engine.ts, ipc.ts
  src/preload/             # index.ts
  src/renderer/
    src/app/               # 入口、路由、主题
    src/features/search/   # 搜索框、结果网格、过滤
    src/features/workspaces/
    src/features/detail/
    src/features/models/
    src/shared/            # api 客户端、SSE、类型、工具
  electron-builder.yml
engine/
  pyproject.toml
  assetfinder/
    __main__.py            # 启动 uvicorn
    app.py                 # FastAPI 组装、中间件、异常
    config.py              # 数据目录、常量、token
    api/                   # routes: workspaces, assets, search, models, events
    core/                  # db.py, lancedb_store.py, events.py, paths.py
    indexing/              # scanner.py, spine.py, apng.py, thumbnails.py, pipeline.py, watcher.py
    search/                # embedder.py, service.py
    models/                # manifest.py, downloader.py, manager.py
  tests/                   # 解析器、扫描聚合、指纹、检索打分
scripts/                   # dev 启动、模型预下载
```

原则：按“业务环节”分文件夹；一个模块只承担一类职责；不为了测试把逻辑拆成碎片；API 路由薄，业务在 service。

## 14. 技术选型明细

| 需求 | 选型 |
| --- | --- |
| 桌面壳 | Electron + electron-vite + electron-builder |
| UI | React 18 + TypeScript + Vite + Ant Design 5 |
| 引擎 | Python 3.11 + FastAPI + uvicorn |
| 存储 | SQLite（`sqlite3` 标准库，WAL）+ LanceDB + PyArrow |
| 向量模型 | Chinese-CLIP ViT-B/16（`cn-clip` + PyTorch CPU） |
| 图片 | Pillow（WebP/APNG/裁剪） |
| 指纹 | xxhash |
| 监控 | watchdog |
| 下载 | httpx + Range 续传 |
| 测试 | pytest（引擎）、vitest（前端少量纯函数）、tsc |

## 15. 可靠性、性能与安全

- SQLite `PRAGMA journal_mode=WAL`、`foreign_keys=ON`；批量写入事务。
- 索引单线程；搜索与 SSE 不阻塞。目标：5 万资产内检索 < 100ms（不含模型首次加载）。
- 缩略图生成失败不阻塞资产入库：状态 `error`，记录 `error` 文本，仍可关键词检索。
- 素材删除只删索引/缓存，绝不删源文件。
- 引擎只绑定回环地址，token 鉴权；路径参数必须位于已配置 workspace 内才允许读取（防目录穿越）。
- 上传图片只存 `tmp/`，限制 20MB，1 小时过期清理。
- 日志写 `<userData>/logs/engine.log`，滚动 5MB。

## 16. 测试策略

- pytest（重点）：
  - `.atlas` 解析与 region 裁剪（含 rotate）
  - Spine `.json` 动画/皮肤/槽位提取
  - APNG 检测与帧元数据
  - 扫描器：Spine 三件套聚合、图集 PNG 去重、排除规则、指纹变更
  - 检索打分合并（用假向量，不加载模型）
  - 模型下载器的哈希校验与断点（用本地 HTTP 夹具）
- 前端：`tsc --noEmit` + `vite build`；关键纯函数（防抖、查询参数构造）用 vitest。
- 手动验收：真实素材目录扫描、以图搜图、APNG 播放、Spine 预览、关网检索、重启增量。

## 17. 风险与对策

| 风险 | 对策 |
| --- | --- |
| CLIP 对“放地上/贴墙上”等功能语义不够准 | 关键词兜底 + 保留 VLM 二期；UI 提示可换更具体描述 |
| 753MB 模型下载慢/失败 | 双镜像、断点续传、SHA 校验、可暂停；未就绪时降级可用 |
| `cn-clip`/torch 在 Windows 安装兼容性 | 第 1 个里程碑先做最小推理 spike 验证；失败则改用 ONNX 导出方案 |
| LanceDB Windows 兼容性 | 先做最小读写 spike；若不可用，退回 sqlite-vec（接口隔离在 `lancedb_store.py`） |
| `.skel` 无法解析动画 | 明确标注，二期接 Spine 官方运行时或自研二进制解析 |
| 大目录首次索引慢 | 后台单线程 + 进度可见 + 可暂停；后续按需加并发 |

## 18. 里程碑

1. **基建与规范**：`docs/architecture.md`、`conventions.md`、`development.md`；仓库骨架；依赖安装；最小推理/lance 读写 spike。
2. **引擎核心**：配置、SQLite、workspaces API、扫描、APNG/Spine 解析、缩略图、关键词浏览、SSE。
3. **模型与语义检索**：下载器、模型加载、向量化、文本检索、以图搜图、补向量。
4. **桌面界面**：搜索、过滤、网格、详情、目录管理、设置、模型下载、状态栏。
5. **实时与增量**：watchdog、防抖、启动增量、删除清理、暂停继续。
6. **验收**：pytest、构建、真实素材手动验收、文档收尾。

## 19. 已定细节与留给构建者的决定

构建者审查后已定（不再询问）：

- 结果分页：搜索与浏览都返回 `{items, total, offset, limit}`；前端窗口化网格 + 滚到底加载下一页；空查询浏览走 SQLite。
- workspace 不允许嵌套/包含；禁用时保留索引但从搜索与总数中排除。
- Spine 聚合仅认同目录同基名；`.json` 优先于 `.skel`；无骨架仅有 atlas 不算资产；跨基名共享 atlas 本期不支持。
- `.skel` 版本前缀用合成夹具验证，读不出则记为未知版本；`.json` 解析走通用字段，覆盖 3.8–4.2 常见结构。
- 跨源与 SSE：Token 允许查询参数；CORS 放开源但不带 credentials，安全依赖回环绑定 + 随机 token。

留给构建者：

- 具体的 Ant Design 主题令牌与卡片视觉细节。
- SSE 重连退避参数、错误提示文案。
- `assets` 表字段索引的最终取舍（`workspace_id`、`kind`、`status` 必建）。
- torch CPU/CUDA extra 的具体版本锁定，以实测兼容为准。
- 预览拼图的具体排版与最大 region 数量。