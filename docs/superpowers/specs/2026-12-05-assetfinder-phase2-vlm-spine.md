# AssetFinder Phase 2：Spine 渲染落库与 VLM 语义层

日期：2026-12-05
状态：待审批
关联：`docs/superpowers/specs/2026-12-04-assetfinder-design.md`

## 1. 背景与硬约束

Phase 1 已实现本地素材索引、CLIP 图像向量、中文关键词检索与以图搜图。真实素材库验收暴露了两个结构性问题：

1. **Spine 资产不能直接用合图文件落库。** 合图（atlas page PNG）是所有 region 的纹理打包，不是角色/道具的最终视觉形态。直接拿合图生成缩略图、图像向量或 VLM 描述，会把“整张纹理集”当成素材本身，偏差极大。
2. **抽象功能语义召回不足。** `能放到地上和贴到墙上的东西` 这类 query，纯 CLIP 零样本只能召回部分落地物，角色动画仍会混入。

本阶段硬约束：

- **Spine 必须先渲染成最终姿态图，再计算缩略图、预览、图像向量与 VLM 描述。**
- **APNG 与 Spine 在详情中必须播放动画，不能只显示静帧。**
- **Spine 有多个动画时，必须提供小型下拉菜单切换动画。**
- 所有能力离线可用；模型下载、渲染、VLM 标注均不得阻塞搜索。

## 2. 目标与非目标

### 目标

- Spine 资产以“渲染后的角色/道具图”为唯一视觉表示落库。
- APNG 详情播放原始动画。
- Spine 详情使用官方 Spine Web Player 播放，并支持动画切换。
- 建立多表示索引：渲染图向量、caption 文本向量、关键词、结构化 facet、动画元数据。
- 查询侧具备意图解析与多路召回融合，不针对单个问法写规则。
- 保持 Phase 1 的离线、本地、可增量特性。

### 非目标

- 不做 Spine 动画编辑器。
- 不为每个动画的每一帧生成向量；动画名与时长进入元数据，视觉向量只代表资产默认姿态。
- 不把 VLM 作为搜索时在线推理依赖；VLM 只做离线资产标注。
- 不做云端同步。

## 3. 总体架构

```text
                    ┌──────────────────────────────┐
                    │ Electron Renderer             │
                    │ - APNG <img> 播放             │
                    │ - Spine Player + 动画下拉     │
                    └──────────────▲───────────────┘
                                   │ HTTP/SSE
┌──────────────────────────────────┴───────────────────────────────┐
│ Python 引擎                                                       │
│                                                                  │
│  Scanner ──► SpineRenderService ──► Thumbnail/Preview             │
│     │              │                     │                        │
│     │              └── 默认姿态 PNG ─────┼──► CLIP 图像向量         │
│     │                                    ├──► VLM caption/facets   │
│     │                                    └──► FTS/关键词            │
│     │                                                             │
│  Query Planner ──► 多路召回 ──► RRF 融合 ──► 重排 ──► 结果         │
└──────────────────────────────────────────────────────────────────┘
```

## 4. Spine 落库：渲染优先

### 4.1 为什么不能直接用合图

Spine 资产通常由以下文件组成：

- `hero.json` / `hero.skel`：骨骼、皮肤、槽位、动画
- `hero.atlas` / `hero.atlas.txt`：region 名称、位置、尺寸、旋转、偏移
- `hero.png`：纹理合图

合图 PNG 里是多个 region 的像素打包，不是骨架组装后的画面。用合图直接做缩略图/向量会出现：

- 一张图里混有多个道具/角色部件，视觉语义混叠
- 角色姿态、朝向、比例与最终呈现不一致
- VLM 会把整张纹理集描述成“图集”，而不是“冰箱/角色/按钮”
- 图像检索会召回“纹理相似的图集”，而不是“视觉相似的素材”

因此，Spine 资产的视觉落库必须经过 **Skeleton 渲染**。

### 4.2 SpineRenderService

新增常驻 Node 渲染 worker：`services/spine-render/`。

- 运行时：官方 Spine Runtime（`@esotericsoftware/spine-core`）
- Canvas：优先 `@napi-rs/canvas`（预编译，无需本地编译）
- 协议：引擎通过 stdio JSON-RPC 调用，避免每个资产启动一次 Node
- 输入：

```json
{
  "skeletonPath": "D:\\...\\hero.json",
  "atlasPath": "D:\\...\\hero.atlas",
  "animation": "idle",
  "time": 0.2,
  "width": 512,
  "height": 512,
  "padding": 24
}
```

- 输出：512×512 透明背景 PNG，以及渲染元数据（实际包围盒、是否越界、使用动画）。
- 渲染策略：
  1. 解析 skeleton 与 atlas。
  2. 选默认动画：优先 `idle` / `run` / `walk` / `default`；没有动画则使用 bind pose。
  3. 取动画时长的 20% 作为代表帧；若动画时长为 0，使用 0。
  4. 计算骨骼包围盒，等比缩放并居中，保留透明边距。
  5. 输出 `renders/spine/{asset_id}/default.png`（512）与 `preview.png`（1024）。
  6. 如首帧为空，尝试 50% / 末尾帧，选非透明面积最大的帧。

> 该 worker 只负责渲染；不依赖 Electron，因此引擎可独立运行。

**备选方案**：若 `spine-core + @napi-rs/canvas` 在当前 Spine 版本/Canvas API 上不可行，使用隐藏 Electron `BrowserWindow` + 官方 Spine Web Player + `capturePage` 作为渲染服务。该方案作为 spike 失败后的兜底，不进入主路径。

### 4.3 渲染版本与缓存

- `render_key = sha256(skeleton + atlas + 纹理文件列表 + worker 版本 + 动画名 + 时间点)`
- 仅当 `render_key` 变化时重新渲染。
- 记录 `meta.render_version`；渲染器升级后触发全量夜间重渲染。
- 不把合图直接写入 `thumbnail_key` / `preview_key`。

### 4.4 Spine 元数据

从 skeleton 与 atlas 确定性地提取：

```json
{
  "spine_version": "4.2.31",
  "animations": [
    { "name": "idle", "duration": 1.2 },
    { "name": "run", "duration": 0.8 }
  ],
  "skins": ["default", "damage"],
  "slots": ["body", "effect"],
  "default_animation": "idle",
  "default_skin": "default",
  "atlas_pages": ["hero.png"]
}
```

这部分不依赖 VLM，必须准确。UI 的动画下拉、播放器初始化、检索中的动画名精确匹配都使用它。

### 4.5 失败降级

- 渲染失败：`status = "incomplete"`，`meta.render_error` 记录原因；**不回退到合图**。
- 缺纹理：不渲染，playable 仍可尝试（播放器会报错），但不进入视觉检索。
- `.skel` 版本不兼容：渲染器报错，标记 incomplete；展示层选择兼容的 player 版本。
- 不允许为了“有图”而使用合图占位。

## 5. VLM 结构化语义层

### 5.1 定位

VLM 是**资产侧离线语义增强**，不是查询侧补丁。

- 输入：该资产的 **Spine 渲染图**（不是 atlas 合图）+ 文件名/目录/动画名/槽位名作为弱证据。
- 输出：结构化 JSON + 自然语言 caption。
- 用途：caption 文本向量、结构化 facet、关键词、查询解析。

### 5.2 Schema

开放式、多值、允许 `unknown`：

```json
{
  "subject": "薄荷绿卡通冰箱",
  "category": ["家电", "容器", "道具"],
  "placement": ["floor", "unknown"],
  "affordance": ["decor", "interactive"],
  "style": ["卡通", "低多边形"],
  "colors": ["薄荷绿", "粉色"],
  "materials": ["塑料"],
  "scene": ["厨房"],
  "view": ["front"],
  "animations": ["idle", "run"],
  "caption_zh": "一个薄荷绿色的卡通冰箱，正面视角，可放置在地面上。",
  "tags": ["冰箱", "厨房", "家电", "落地"],
  "confidence": 0.82
}
```

约束：

- `placement` 规范值：`floor` / `wall` / `ceiling` / `hanging` / `ui` / `unknown`，多值。
- 无法判断时填 `unknown`，禁止臆测。
- `animations` 来自确定性元数据，不由 VLM 生成。
- caption 必须包含：主体 + 外观 + 视角 + 可推断的空间/使用语义。

### 5.3 Prompt 原则

- 明确输入是“渲染后的素材图”，不是纹理集。
- 强制 JSON schema，`temperature=0`。
- 要求给出 `confidence`；低置信度允许 `unknown`。
- 对“能否落地/贴墙”这类功能语义，要求说明证据（外观、形态、目录名）；无法说明则 unknown。
- 抽检 5% 人工复核；低置信度不进入硬过滤，只做软加权。

### 5.4 模型与批处理

- 首选：Qwen2.5-VL-3B-Instruct（int4/GGUF，本地离线）。
- 以资产为单位批处理；低优先级后台队列；可暂停/续跑。
- 3528 个资产在 CPU 上可能需数小时，允许夜间批处理；不影响搜索。
- `vlm_version` 写入 assets；升级后按需重标注。
- 没有 VLM 时：caption 由“文件名 + 目录 + 动画名 + CLIP 标签”兜底，检索仍可用。

## 6. 查询理解与混合检索

### 6.1 查询解析

用小文本 LLM（Qwen2.5-1.5B-Instruct）或规则解析器，把自然语言转成：

```json
{
  "intent": "find_by_semantic",
  "filters": { "kind": ["spine", "image"] },
  "soft_facets": { "placement": ["floor", "wall"], "category": ["道具", "家具"] },
  "expansions": ["落地", "贴墙", "摆件", "挂件"],
  "negative": [],
  "weights": { "image": 0.35, "caption": 0.45, "keyword": 0.20 }
}
```

原则：

- 查询解析是通用层，不写死单个短语。
- `placement` 只做软加权，除非高置信度且用户明确要求硬过滤。
- 解析失败/模型不可用时，退回纯混合召回。

### 6.2 多路召回

- 图像向量：CLIP 渲染图向量
- caption 向量：caption/tags 文本向量
- 关键词：SQLite FTS（名称、路径、动画名、caption）
- facet：placement / category / style / scene
- 动画名：确定性匹配 `attack`、`idle` 等

### 6.3 融合与重排

- 先各路召回 Top K（如 200），用 RRF 融合：

```text
score = Σ 1 / (k + rank_i)
```

- 可选重排：Top 50 用小型 cross-encoder / 小 VLM 对 `query + caption + facets` 重排。
- 动画名、目录名、文件名精确命中给固定 boost，避免被语义分淹没。

## 7. APNG / Spine 展示

### 7.1 APNG

- 详情页使用原始 APNG 文件，而不是缩略图。
- API `GET /api/assets/{id}/preview` 对 `kind=apng` 返回原始文件，Media Type 使用 `image/apng`。
- React 详情使用 `<img src={previewUrl}>`；Chromium 原生播放 APNG。
- 网格卡片仍用静态 WebP 缩略图（性能），但显示 `APNG` 标记；点击详情播放。

### 7.2 Spine Player

- 依赖：`@esotericsoftware/spine-player`（按 Spine 版本路由）。
- 新增 `SpinePlayer.tsx`：

```tsx
new SpinePlayer(container, {
  jsonUrl,          // 或 binaryUrl
  atlasUrl,
  animation: defaultAnimation,
  showControls: false,
  alpha: true,
  backgroundColor: "#00000000",
  success: (player) => player.setAnimation(animation, true),
});
```

- 播放器加载 skeleton + atlas + 纹理；纹理通过 API 文件端点提供。
- 详情页按 `kind` 分支：
  - `apng` → `<img>` 播放
  - `spine` → `<SpinePlayer>` 播放
  - `image` → 静图

### 7.3 多动画下拉

- 详情头部放一个小型 `Select`：

```tsx
<Select
  size="small"
  value={animation}
  onChange={(name) => player.setAnimation(name, true)}
  options={animations.map(({ name }) => ({ label: name, value: name }))}
/>
```

- 动画名来自 `meta.animations`，不依赖 VLM。
- 只有一个动画时隐藏下拉；多个动画时显示。
- 提供播放/暂停、速度（0.5×/1×/1.5×）可选，但下拉是硬要求。
- 切换动画保持当前皮肤；默认皮肤从 `meta.default_skin` 读取。

### 7.4 API 变更

- `GET /api/assets/{id}/spine/manifest`
  - 返回 `skeletonUrl` / `atlasUrl` / `textureUrls` / `animations` / `skins` / `spineVersion` / `defaultAnimation`
- `GET /api/assets/{id}/spine/file/{relativePath}`
  - 在 asset 目录内做路径校验，按扩展名返回正确 MIME
- `GET /api/assets/{id}/render?size=512|1024`
  - 返回渲染 PNG，用于海报/缩略图
- `GET /api/assets/{id}/preview`
  - APNG 返回原文件；Spine 返回渲染海报（详情播放由 player 负责）

## 8. 数据模型变更

`assets` 新增字段：

| 字段 | 类型 | 说明 |
|---|---|---|
| `render_key` | TEXT | 渲染输入指纹 |
| `render_path` | TEXT | 默认姿态 PNG 路径 |
| `spine_version` | TEXT | 3.8 / 4.0 / 4.1 / 4.2 |
| `animations_json` | TEXT | `[{name,duration}]` |
| `skins_json` | TEXT | 皮肤列表 |
| `default_animation` | TEXT | 默认动画 |
| `vlm_version` | TEXT | VLM 标注版本 |
| `vlm_confidence` | REAL | 标注置信度 |
| `facets_json` | TEXT | placement/category/style 等 |

`meta_json` 保留原有动画/尺寸/帧数，新增 `render_error`、`render_version`。

## 9. 索引流水线变更

```text
discover Spine triplet
  → parse skeleton/atlas metadata (animations/skins/version)
  → SpineRenderService.render(default pose)
  → thumbnail/preview from render
  → CLIP image vector from render
  → VLM caption/facets (offline, optional)
  → caption text vector + FTS + facets
  → save assets/file records
```

关键规则：

- `kind=spine` 的 `thumbnail_key`、`preview_key`、图像向量、VLM 输入全部来自渲染图。
- atlas page PNG 不再作为该 Spine 资产的独立图片索引。
- 渲染失败时 `status=incomplete`，不生成合图缩略图。
- 旧索引迁移：清空 Spine 的 atlas 派生缩略图/向量，按 `render_key` 全量重渲染。

## 10. 评测

在真实库 `D:\work\zuoyebang\shizi-animation` 上建立 50–100 条 query 的评测集：

- 关键词类：`冰箱`、`按钮`、`背景`
- 功能类：`能放到地上和贴到墙上的东西`、`悬挂的装饰`
- 动画类：`攻击动画`、`待机循环`
- 组合类：`厨房里的卡通家电`

指标：

- Recall@10 / nDCG@10 / MRR
- 人工抽检 20 条排序结果
- 渲染失败率、VLM 低置信度比例、查询耗时

目标：

- 语义查询 P95 < 300ms（不含首次模型加载）
- 图像检索 < 100ms
- Spine 渲染失败率 < 2%（缺失纹理除外）

## 11. 性能与资源

- Spine 渲染：870 个资产，单个约 50–200ms；可并行 2–4 个 worker。
- VLM 标注：3528 个资产，CPU 可能数小时；夜间低优先级；可续跑。
- 存储：每个 Spine 512 PNG + 1024 preview 约 200–500KB；可接受。
- 搜索期间 VLM/渲染任务暂停或降速，避免阻塞 UI。

## 12. 风险与对策

| 风险 | 对策 |
|---|---|
| Spine Runtime 许可证 | 使用官方 runtime，遵守 Spine Runtimes License；在 README 注明 |
| `.skel`/版本不兼容 | 按 `spine_version` 路由 player；渲染失败标记 incomplete |
| Node Canvas 兼容性 | 先做 spike；失败则用隐藏 Electron BrowserWindow 渲染 |
| VLM 幻觉/落地语义不准 | 低置信度 `unknown`，只做软加权；人工抽检 |
| APNG 不播放 | 详情用原始文件 + `image/apng`；加回归测试 |
| 多动画切换状态 | player 实例单例；切换调用 `setAnimation`，不重建播放器 |
| 合图误用回归 | 测试断言 Spine 的 thumbnail/render 路径来自 `renders/spine/` |

## 13. 任务拆分

1. **Spike：Spine 渲染 worker**
   - 用真实 `.json/.atlas/png` 渲染默认姿态
   - 验证 3.8 / 4.2 各一份
   - 失败则验证 Electron 隐藏窗口方案
2. **索引：渲染与元数据**
   - scanner 提取 animations/skins/version
   - render_key 缓存、缩略图、预览
   - 清空旧合图派生数据并重建
3. **展示：APNG / Spine Player / 下拉**
   - 详情分支、播放器、动画下拉、API
4. **VLM 标注**
   - schema、prompt、批处理、版本化、抽检
5. **查询理解与混合召回**
   - 查询解析、多路召回、RRF、可选重排
6. **评测与上线**
   - 50–100 query 评测集、指标、灰度