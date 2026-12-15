# 开发与运行

## 1. 环境要求

- Node >= 22、pnpm >= 10
- Python >= 3.11、uv
- Windows / macOS / Linux
- 默认 CPU 推理；CUDA 为非必需可选增强

## 2. 安装

```bash
uv sync --project engine
pnpm --dir desktop install
npm --prefix services/spine-render install
```

首次安装会下载 CPU 版 PyTorch（约 200MB）与 sqlite-vec 依赖。若 `cn-clip` 或 `sqlite-vec` 在目标平台安装失败，先停止并报告，不要自行替换模型/向量方案。

## 3. 启动

```bash
pnpm --dir desktop dev
```

Electron main 会自动拉起 Python 引擎，数据目录使用 Electron `userData`（开发态通常为 `%APPDATA%/assetfinder-desktop`；以设置页 MCP 集成中显示的运行时文件路径为准）。只调试引擎时可以：

```bash
ASSETFINDER_DATA_DIR="$TEMP/assetfinder-dev" ASSETFINDER_TOKEN=dev ASSETFINDER_PORT=8765 \
  uv run --project engine python -m assetfinder
```

引擎日志在终端输出的同时写入 `<数据目录>/logs/engine.log`（5MB 轮转，保留 3 份）；安装版没有终端时到该文件排查。

界面顶部“引擎活动”入口和底部状态栏读取 `GET /api/activity` + SSE `activity`；暂停/继续/停止通过 `POST /api/activity/{task_id}/pause|resume|cancel`。旧的 `/api/index/status`、`/api/models/{id}/pause|retry`、`/api/vlm/pause|resume|stop` 与对应进度事件已移除，调试时不要再调用。

MCP 集成还需要构建 stdio 桥：

```bash
pnpm --dir desktop build:mcp
```

产物为 `desktop/out/mcp/server.mjs`；设置页“MCP 集成”会按开发/打包形态生成 Claude Code 与 Codex 配置。修改 `desktop/src/mcp/` 后重新执行 `build:mcp`。

## 4. 测试

```bash
uv run --project engine pytest engine/tests -v
pnpm --dir desktop test
pnpm --dir desktop typecheck
pnpm --dir desktop build
```

MCP 与托盘的端到端验收：

1. `pnpm --dir desktop build:mcp` 后启动应用；
2. 设置页复制 Claude Code 命令并执行，调用 `search_assets`；
3. 用 Codex 配置片段重复一次；注意 Codex `approval_policy = "never"` 会拒绝 MCP 工具调用；
4. 关闭窗口到托盘，再次调用工具；
5. 启动第二个实例，确认隐藏窗口被唤回；
6. 托盘“退出”后，确认工具返回“AssetFinder 未运行”且引擎进程已停止。

## 5. 模型

语义检索与以图搜图依赖 Chinese-CLIP ViT-B/16：

- 模型文件：`<数据目录>/models/clip-cn-vit-b-16/clip_cn_vit-b-16.pt`
- 大小约 753MB，SHA256 见 `engine/assetfinder/models/model_manifest.json`
- 可在应用设置中下载；下载、校验、加载三个阶段与暂停/停止在顶部“引擎活动”中查看和操作；也可手动放入上述路径，应用会校验哈希。
- 未就绪时：扫描、缩略图、关键词浏览、详情预览均可用；语义搜索与以图搜图关闭。

集成测试可用 `ASSETFINDER_TEST_MODEL=<模型路径>` 启用真实模型编码用例，默认跳过。

视觉语义标注（可选）依赖 Qwen2.5-VL-3B-Instruct GGUF：

- 模型目录：`<数据目录>/models/qwen2.5-vl-3b-instruct/`
- 文件：主模型 `Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf`（约 1.9GB）+ `mmproj-...-Q8_0.gguf`（约 0.8GB）
- 设置页“视觉语义标注（VLM）”中下载；下载/校验进度、运行时启动与标注进度在顶部“引擎活动”中查看，可暂停/继续/停止。运行时释放使用设置页的“停止运行时”。
- 运行时使用随包内置的 llama.cpp Vulkan 版本；有 Vulkan GPU 时自动 offload，否则回退 CPU。
- 未下载/未标注时不影响普通检索；已有 caption 会参与关键词与 facet 加权。

## 6. 已知限制

- Spine 渲染服务只支持 Spine 3.8（真实素材库全部为 3.8）；4.x 需要后续版本路由。
- Spine `.skel` 只读取版本前缀，不解析动画列表；`.json` 格式支持动画/皮肤/槽位名称。
- Spine 落库使用骨架渲染图，不直接使用 atlas 合图；详情使用 Spine 3.8 Web Player 播放，多动画通过下拉切换。
- 安装包不内置 753MB 的 CLIP 模型和约 2.7GB 的 VLM 模型；首次启动需在设置中下载，或手动放入数据目录。模型加载失败时语义检索、以图搜图或 VLM 标注关闭，扫描与浏览仍可用。
- Spine 预乘只认 atlas 的 `pma` 声明；没有声明时统一按非预乘处理，不读取 Cocos meta、不做像素推断；详情可手动切换。
- 文本召回不使用文件名/路径；未完成 VLM 标注的素材只能依赖 CLIP 视觉向量。VLM 覆盖率与标注质量决定文本检索上限。
- `caption_version` 迁移会清理依赖文件名/目录名的旧 caption 和旧 VLM 标注；升级后需要在设置页重新标注。
- benchmark 的 `expect` 目前以文件名 pattern 作为标注来源，只适合做回归；语义验收应改成人工/视觉确认的 asset id 真值。
- 向量检索使用 sqlite-vec 的 `vec0` 暴力 KNN，适合 10 万～30 万资产；百万级规模需要重新评估 ANN 索引方案。
- 升级到 SQLite 向量存储后，旧版向量存储目录会在首次启动自动删除，删除失败会记录日志并在下次启动重试；历史 caption 向量不迁移（caption 模式默认关闭）。
- 安装包包含 llama.cpp（MIT）Vulkan 运行时，但不含模型文件。
- VLM 全库标注耗时取决于 GPU/CPU；CPU 可能数小时。标注期间可暂停，搜索仍可用。

## 7. 打包

先确认依赖已安装（尤其是 Spine 渲染服务的原生 canvas）：

```bash
uv sync --project engine
npm --prefix services/spine-render install
uv pip install --python engine/.venv pyinstaller pyinstaller-hooks-contrib
```

生成 Windows 安装包：

```bash
uv run --project engine python scripts/package_app.py
```

脚本依次执行：

1. PyInstaller onedir 打包 Python 引擎到 `build/engine/assetfinder-engine`；需通过 `--collect-binaries sqlite_vec` 收集 `vec0` 原生库，打包后确认产物中存在 `vec0.dll`（其他平台为对应动态库），否则向量表无法加载；
2. 复制本机 `node` 到 `build/node`；
3. 构建 Electron 壳并生成 `desktop/dist/AssetFinder-<version>-setup.exe`。

安装包包含 Electron、Python 引擎、Spine 渲染服务（含 `node_modules`）、llama.cpp VLM 运行时与 Node 运行时；不包含 CLIP/VLM 模型。安装后引擎从 `resources/engine` 启动，Spine 服务从 `resources/spine-render` 启动，VLM 从 `resources/vlm` 启动，数据目录使用 Electron `userData`。

Electron 构建同时生成 `out/mcp/server.mjs`，由 electron-builder `extraResources` 放入 `resources/mcp`；托盘图标放入 `resources/tray.png` 与 `resources/trayTemplate.png`。

## 8. Benchmark

提交前必须跑基准评测（先设置安装版数据目录）：

```bash
ASSETFINDER_DATA_DIR="$APPDATA/assetfinder-desktop" \
  uv run --project engine python scripts/benchmark.py
```

包含：

- `benchmark_search.py`：28 条常规查询 + 4 条人工回归查询（小鸟、挂墙装饰、闹钟、雪人）。通过条件：回归集 hit@10 ≥ 0.75、MRR ≥ 0.40；应用实际使用的 `image+facets` 变体常规 hit@10 不得比 baseline 低 0.02，平均延迟 ≤ 1000ms。
- `benchmark_render.py --rerender-blanks`：统计 ready Spine 的空白缩略图（alpha=0）和“不完整代表帧”（`render_alpha / render_max_alpha < 0.5`）。通过条件：空白率 ≤ 1%，不完整率 ≤ 5%。`render_alpha`/`render_max_alpha` 由渲染器在选帧时写入，避免重复逐帧渲染。
- `benchmark_caption_retrieval.py`：程序化 self-retrieval——用 VLM 产出的 `subject` / `caption_zh` 直接做 CLIP 文本查询，统计同一资产能否被自己的语义召回。不依赖人工标注；命中率低说明“标注→图像向量”对齐不足或 CLIP 中文编码能力有限。
- 结果写入 `evaluation/latest-search-benchmark.json`、`latest-render-benchmark.json` 与 `latest-caption-benchmark.json`（已 gitignore）。

2026-12-08 实测：常规集 hit@10/MRR/nDCG = 0.786/0.762/0.768，回归集 1.000/1.000/1.000，平均检索 83ms；Spine 空白缩略图 4/845。

## 9. 本地验收

```bash
uv run --project engine python scripts/make_samples.py "$TEMP/assetfinder-samples"
pnpm --dir desktop dev
```

在界面中添加生成的 `样例` 目录，依次验证：顶部“引擎活动”入口与抽屉（扫描文件数、阶段、当前素材、进度、ETA、暂停/继续/停止）、关键词“木箱”、APNG 单帧缩略图与悬停动画、Spine 动画名与悬停播放、Spine 预乘 Alpha 开关、详情预览与定位、搜索框粘贴图片（“正在识别参考图…”）、删除目录不删源文件、重启增量扫描、断网检索。VLM 就绪后额外验证：下载/校验/加载、开始标注、标注进度在活动中心、暂停继续、caption 出现在详情与关键词检索。

MCP 与托盘额外验证：

- 设置页“MCP 集成”能生成正确的 Claude Code 命令与 Codex `config.toml` 片段，复制路径为当前安装/开发形态；
- Claude Code 调用 `search_assets` 返回 JSON、资源路径和缩略图；
- Codex 在允许审批的模式下调用同一工具；
- 点击关闭按钮后窗口隐藏，进程、引擎与 MCP 继续可用；
- 托盘“显示主窗口”或第二实例能恢复窗口；托盘“退出”后引擎停止、运行时文件删除，MCP 返回未运行错误。

只有 Electron 壳的构建命令是 `pnpm --dir desktop build`；完整安装包使用第 7 节的 `scripts/package_app.py`。

## 10. 真实素材库验收

测试路径：`D:\work\zuoyebang\shizi-animation`。

2026-12-15 实测（当前工作副本规模）：

- 目录约 42.6 万个文件，其中 16.9 万个 `.svn-base`（隐藏目录整体跳过）。
- 发现 158,545 个资产：147,235 图片 + 11,310 Spine。
- 发现阶段 32.8s：不再逐文件打开 PNG，APNG 改到索引阶段识别。
- 首次全量索引耗时随资产数线性增长，大库需要数小时；顶部“引擎活动”与底部状态栏显示扫描文件数/当前素材/阶段/进度/ETA，支持暂停、继续、停止；索引期间可以搜索已入库素材。
- 9.IP动画（531 资产）实测：活动抽屉能显示 `处理素材 · 生成缩略图`、当前素材、done/total、ETA；暂停后状态栏显示“已暂停”，继续/停止与排队任务取消均生效。
- Windows watchdog 默认监听 `LAST_ACCESS`，索引读取源文件会触发“文件变化”并排队重扫；已从监听掩码中移除该标志，重启后不再出现自触发的后续扫描。
- 只需要部分素材时，添加互不包含的子目录或在素材库设置里配置排除规则。

2026-12-05 小规模快照实测：

- 结构索引：3528 个资产（2658 图片 + 870 Spine），7 个不完整（1 个缺引用图片，6 个 Spine 图集 region 与 skeleton 不匹配导致渲染失败），`.svn/` 隐藏目录被跳过；支持 `.atlas.txt` 后缀图集。
- Spine 渲染：870 个中 863 个成功生成 512px 姿态图；失败的 6 个保留 skeleton/atlas 供播放器尝试，但不进入视觉向量。
- 关键词检索：`成长岛`、`GXG`、`按钮`、`背景` 均命中。
- 语义检索：3528 条向量全部生成；查询耗时约 47–132ms。
- 以图搜图：查询耗时约 31–45ms。
- 浏览首屏：约 19ms。

性能修正：向量写入改为按批（索引每 256 条、补算每 200 条）在单事务中先删旧向量再插入，避免逐条写入放大；检索结果改为单次批量水合 `get_asset_cards()` 并按当前资产元数据最终过滤，避免每条结果打开一次 SQLite 连接。文本查询向量增加 256 条 LRU 缓存。

结构化语义层（Phase 2 第一步）：`scripts/classify_facets.py` 用现有 CLIP 图像向量做零样本分类，并融合名称/目录词法先验（家具、角色、UI、背景、特效等），为每个资产写入 `placement/category/color/style` facets（需模型已下载）。查询侧 `query_planner.py` 提取空间/类别/颜色词并生成扩展，检索时对 facet 命中做软加权。

facet 规则：角色/特效不参与 placement 加权；placement 的中文别名（地面/落地/墙面/贴墙/悬挂/按钮/背景）写入 meta，可被关键词命中。真实库实测该 query 的 Top 结果由“冰箱/角色混杂”变为桌子、椅子、冰箱、地毯等落地物，角色序列明显后移。VLM 生成 caption 仍是下一层增强。

评测闭环：`evaluation/queries.json` + `scripts/evaluate_search.py`，覆盖 28 条真实查询，输出 hit@10 / MRR / nDCG@10。2026-12-05 基线：无扩展 0.464 / 0.287 / 0.329；查询扩展 0.750 / 0.597 / 0.633；叠加 facet+词法先验 0.786 / 0.685 / 0.709。

Spine 代表帧：渲染器最多采样 6 个动画/时间点，选非透明面积最大帧；`meta.render_time/render_alpha` 记录选择。重建后 844/870 个 Spine 带代表帧元数据。自动选帧后 hit@10 持平 0.786，MRR/nDCG 略降至 0.609/0.651，说明“面积最大”不一定语义最代表，后续需要按评测做帧策略 A/B。