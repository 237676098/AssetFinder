# AssetFinder 架构

## 1. 进程边界

```
Electron main ── spawn ──> Python 引擎（FastAPI / uvicorn）
     │                         │
     │ preload 注入 baseUrl+token
     ▼                         ▼
React renderer ─── HTTP + SSE ──> 127.0.0.1:<random>
```

- **main**：窗口生命周期、选择空闲端口、生成随机 token、拉起/回收引擎、文件对话框、`shell.showItemInFolder`。打包后从 `resources/engine` 启动 PyInstaller 引擎，Spine 服务位于 `resources/spine-render`，并优先使用 `resources/node`。
- **renderer**：所有数据通过引擎 HTTP API 获取；不直接读写文件系统。
- **engine**：扫描、解析、缩略图、向量、检索、模型下载、文件监听。可独立启动，便于 pytest/curl 调试。
- 引擎只绑定回环地址；`/api/*` 全部校验 token（header 或 `?token=`）；CORS 放开源但不用 credentials，安全边界由回环 + 随机 token 构成。

## 2. 数据目录

由 `ASSETFINDER_DATA_DIR` 指定（Electron 用 `app.getPath("userData")`）：

| 路径 | 内容 |
| --- | --- |
| `assetfinder.db` | SQLite（WAL）：目录、资产、文件指纹、设置 |
| `lance/` | LanceDB 向量表 |
| `thumbnails/` | 256px WebP 卡片缩略图 |
| `previews/` | Spine 图集预览拼图 |
| `models/` | 下载的模型文件 |
| `tmp/` | 以图搜图临时上传与缩略图 |
| `logs/` | 引擎日志 |

## 3. 存储职责

- **SQLite**：资产元数据、workspace 配置、文件级指纹、检索关键词与浏览分页。关键词匹配用 `LIKE`（数万条规模足够快，且规避中文 trigram 两字词问题）。
- **LanceDB**：仅存 `asset_id/workspace_id/kind/status/vector`，cosine 检索；标量过滤下推到 LanceDB。
- **Spine 元数据**：索引时优先读取 Cocos prefab 的 `premultipliedAlpha`，其次看 atlas 的 `pma` 声明，最后才根据贴图半透明像素推断，供 Web Player 选择正确的混合模式。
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

- 文本：CLIP 文本编码 → LanceDB top 200 → SQLite 水合 → LIKE 命中加成/补充 → 排序分页。
- 图片：搜索框直接粘贴剪贴板图片上传编码进内存缓存 → 图像向量检索；图文同时存在时 `0.65 * image + 0.35 * text`（“图文并重”为 0.5/0.5）。
- 空查询：SQLite 按 `indexed_at DESC` 分页浏览。
- 类型切换（全部 / 图片 / APNG / Spine）只过滤检索结果，不改变索引；普通搜索把 `kind` 下推到 LanceDB，相似搜索从同一组 filters 读取。
- 已禁用 workspace 的资产永远不参与检索与总数。

### 网格悬停预览

- 网格默认只加载静态 WebP 缩略图，并用 `contain` 完整显示素材；APNG / Spine 卡片悬停 300ms 后按需加载动画，移开立即卸载。
- APNG 缩略图取中间帧；悬停时直接播放原始 APNG。Spine 复用内嵌 3.8 播放器，同一时刻只保留一个预览实例，离开时停止渲染并释放 WebGL 上下文。
- Spine 播放器不写死 viewport，按动画实际包围盒自动缩放，避免大尺寸或偏移的骨架显示不全。
- Spine 默认使用索引推断的 `premultiplied_alpha`；Cocos prefab 有明确设置时以 prefab 为准。详情页提供“预乘 Alpha”开关，遇到发亮/发暗异常可手动切换。
- 实测（3528 素材、266×150 卡片）：悬停后合计约 350ms 出现动画（含 300ms 防误触延迟），热加载 14ms，悬停播放 57fps、无超过 50ms 的长任务。

## 6. 错误处理

- API 错误统一 `{"code": str, "message": str}`。
- 单资产解析失败记录 `status="error"` 与错误文本，不中断整批。
- 模型缺失/损坏时语义检索关闭，关键词与浏览保持可用；UI 展示可行动的下载提示。
- 所有路径在读取前 `resolve()` 并校验位于已登记的 workspace 或缓存目录内。