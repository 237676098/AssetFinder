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

首次安装会下载 CPU 版 PyTorch（约 200MB）与 LanceDB 依赖。若 `cn-clip` 或 LanceDB 在目标平台安装失败，先停止并报告，不要自行替换模型/向量方案。

## 3. 启动

```bash
pnpm --dir desktop dev
```

Electron main 会自动拉起 Python 引擎，数据目录使用 Electron `userData`（Windows 通常为 `%APPDATA%/AssetFinder`）。只调试引擎时可以：

```bash
ASSETFINDER_DATA_DIR="$TEMP/assetfinder-dev" ASSETFINDER_TOKEN=dev ASSETFINDER_PORT=8765 \
  uv run --project engine python -m assetfinder
```

## 4. 测试

```bash
uv run --project engine pytest engine/tests -v
pnpm --dir desktop test
pnpm --dir desktop typecheck
pnpm --dir desktop build
```

## 5. 模型

语义检索与以图搜图依赖 Chinese-CLIP ViT-B/16：

- 模型文件：`<数据目录>/models/clip-cn-vit-b-16/clip_cn_vit-b-16.pt`
- 大小约 753MB，SHA256 见 `engine/assetfinder/models/model_manifest.json`
- 可在应用设置中下载/暂停/重试；也可手动放入上述路径，应用会校验哈希。
- 未就绪时：扫描、缩略图、关键词浏览、详情预览均可用；语义搜索与以图搜图关闭。

集成测试可用 `ASSETFINDER_TEST_MODEL=<模型路径>` 启用真实模型编码用例，默认跳过。

## 6. 已知限制

- Spine 渲染服务只支持 Spine 3.8（真实素材库全部为 3.8）；4.x 需要后续版本路由。
- Spine `.skel` 只读取版本前缀，不解析动画列表；`.json` 格式支持动画/皮肤/槽位名称。
- Spine 落库使用骨架渲染图，不直接使用 atlas 合图；详情使用 Spine 3.8 Web Player 播放，多动画通过下拉切换。
- Spine 渲染服务只支持 3.8；4.x 需后续版本路由。渲染失败的资产标记为不完整，不回退合图。
- 本期安装包配置只覆盖 Electron 壳；PyInstaller 侧车打包与签名在后续阶段完成。发版前必须把引擎打成独立可执行文件并通过 `ASSETFINDER_ENGINE_DIR` 指向它，否则安装包无法启动引擎。
- 本期不做 VLM 自动描述；需求中的“放地上/贴墙上”等功能语义依赖 CLIP 零样本能力与关键词兜底。

## 7. 本地验收

```bash
uv run --project engine python scripts/make_samples.py "$TEMP/assetfinder-samples"
pnpm --dir desktop dev
```

在界面中添加生成的 `样例` 目录，依次验证：索引进度、关键词“木箱”、APNG 三格缩略图、Spine 动画名、详情预览与定位、以图搜图、删除目录不删源文件、重启增量扫描、断网检索。

只有 Electron 壳的打包命令是 `pnpm --dir desktop build`；`electron-builder.yml` 已就绪，但在补齐引擎侧车打包前不要发布安装包。

## 8. 真实素材库验收

测试路径：`D:\work\zuoyebang\shizi-animation`（3509 张 PNG、869 个 atlas、870 个 Spine JSON、27 张 JPG）。

2026-12-05 实测结果：

- 结构索引：3528 个资产（2658 图片 + 870 Spine），7 个不完整（1 个缺引用图片，6 个 Spine 图集 region 与 skeleton 不匹配导致渲染失败），`.svn/` 隐藏目录被跳过；支持 `.atlas.txt` 后缀图集。
- Spine 渲染：870 个中 863 个成功生成 512px 姿态图；失败的 6 个保留 skeleton/atlas 供播放器尝试，但不进入视觉向量。
- 关键词检索：`成长岛`、`GXG`、`按钮`、`背景` 均命中。
- 语义检索：3528 条向量全部生成；查询耗时约 47–132ms。
- 以图搜图：查询耗时约 31–45ms。
- 浏览首屏：约 19ms。

性能修正：LanceDB 逐条 upsert 会产生大量小 fragment，索引结束后必须调用 `optimize()` 合并；检索结果改为单次批量水合 `get_asset_cards()`，避免每条结果打开一次 SQLite 连接。文本查询向量增加 256 条 LRU 缓存。

结构化语义层（Phase 2 第一步）：`scripts/classify_facets.py` 用现有 CLIP 图像向量做零样本分类，并融合名称/目录词法先验（家具、角色、UI、背景、特效等），为每个资产写入 `placement/category/color/style` facets（需模型已下载）。查询侧 `query_planner.py` 提取空间/类别/颜色词并生成扩展，检索时对 facet 命中做软加权。

facet 规则：角色/特效不参与 placement 加权；placement 的中文别名（地面/落地/墙面/贴墙/悬挂/按钮/背景）写入 meta，可被关键词命中。真实库实测该 query 的 Top 结果由“冰箱/角色混杂”变为桌子、椅子、冰箱、地毯等落地物，角色序列明显后移。VLM 生成 caption 仍是下一层增强。

评测闭环：`evaluation/queries.json` + `scripts/evaluate_search.py`，覆盖 28 条真实查询，输出 hit@10 / MRR / nDCG@10。2026-12-05 基线：无扩展 0.464 / 0.287 / 0.329；查询扩展 0.750 / 0.597 / 0.633；叠加 facet+词法先验 0.786 / 0.685 / 0.709。

Spine 代表帧：渲染器最多采样 6 个动画/时间点，选非透明面积最大帧；`meta.render_time/render_alpha` 记录选择。重建后 844/870 个 Spine 带代表帧元数据。自动选帧后 hit@10 持平 0.786，MRR/nDCG 略降至 0.609/0.651，说明“面积最大”不一定语义最代表，后续需要按评测做帧策略 A/B。