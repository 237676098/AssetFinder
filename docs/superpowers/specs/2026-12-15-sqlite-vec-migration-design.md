# AssetFinder 向量存储迁移到 SQLite + sqlite-vec 设计

日期：2026-12-15
状态：待实现
关联：`docs/architecture.md`、`docs/development.md`

## 1. 背景与问题

2026-12-15 一次电脑重启后，安装版 AssetFinder 在已有 11,367 个素材的情况下，任意查询都返回 0 条结果。引擎日志显示：

```text
RuntimeError: lance error: Encountered corrupt file
.../lance/assets.lance/_versions/18446744073709504556.manifest:
Invalid format: magic number does not match, manifest is 798105 bytes
```

现场检查与复现结论：

1. **断电期间写入的文件变成全零**。最新 3 个 asset manifest 和 1 个 data 文件被写成 `\x00`，尾部 `LANC` magic 不存在。这是 Windows 写回缓存在强杀/断电时未落盘的典型结果。
2. **LanceDB 不会自动回退**。打开表时只认最新 manifest，损坏就直接报错；手动删掉损坏 manifest 后可以打开旧版本，但旧版本引用的 data 文件也被写坏，查询继续报 `file does not appear to be a Lance file`。
3. **引擎静默降级**。`VectorStore._open()` 捕获异常后返回空表，语义检索返回空；SQLite 中 11,343 个素材的 `embedding_version` 仍非空，补算任务不会重跑。用户看到的就是“什么都没了”，没有报错、没有提示。
4. **存储用量被写法放大**。11,342 条 512 维向量原始体积约 23 MB，但 `lance/` 目录 9.5 GB：data 977 MB、`_versions` 7.7 GB、18,394 个 fragment、36,793 个 manifest、约 47,000 次提交。

根因不是“素材数据损坏”。源素材与 SQLite 元数据完好，损坏的是可重算的向量缓存。真正的问题是：

- 当前实现**每个素材一次 `upsert` = 一次 LanceDB commit**。manifest 每版列出全部 fragment，随 fragment 数线性膨胀；十几万素材时写放大、磁盘占用和断电窗口都会失控。
- 当前实现**没有创建 ANN 索引**，LanceDB 实际执行全量暴力扫描。我们承担了 fragment/manifest/compaction 的复杂度，却没有用上它的索引能力。
- 向量与 `embedding_version` 分属两个存储、两次提交，缺少可验证的一致性；向量表不可读时也没有任何自愈或提示。
- SQLite 只存元数据，已经是稳定的单库；把向量放进第二个存储引擎，引入了不必要的跨库一致性和故障面。

## 2. 目标与非目标

### 目标

- 把图片向量与 caption 向量迁到主 SQLite 库，使用 `sqlite-vec` 的 `vec0` 虚拟表。
- **彻底移除 LanceDB**：依赖、模块、配置项、测试、脚本、打包产物、当前文档与本地数据目录全部清理；不保留兼容层、回滚开关或旧目录读取路径。
- 向量与素材元数据同库；写入按批次提交，避免“每素材一次 commit”。
- 检索行为保持现有语义：文本/图片/图文检索、kind 过滤、workspace 过滤、only_ready、尺寸后过滤、关键词补充与排序加分不变。
- 首次升级时删除旧 `lance/` 目录，并清空历史 `embedding_version`，由现有 `embedding_backfill` 任务重算一次；索引扫描与补算逻辑继续复用。
- 崩溃后行为可预期：已提交批次保留；未提交批次回滚；向量已写但标记未写的素材会被补算覆盖。最多重复计算，不会出现“标记已嵌入但没有向量”。
- 素材重建后，向量与 `kind/status` 元数据必须与 `assets` 表当前值一致；不能因为重新索引失败而留下旧向量。
- 保持 100k～300k 素材规模下可用的检索延迟与磁盘占用。
- 保持安装包可打包、可运行；Windows 为第一验证目标。

### 非目标

- 不引入 ANN/HNSW/IVF 索引。`sqlite-vec` 本期是暴力检索；百万级以上再评估 DiskANN 或独立向量库。
- 不改变检索排序算法、facet 加权、关键词扩展、VLM 标注流程与 caption 质量策略。
- 不迁移历史 caption 向量。caption 检索当前默认关闭（`caption_mode=off`）；已有 VLM 标注文本仍保留在 SQLite，重新标注时会重新生成 caption 向量。
- 不改 SQLite 中 `assets/asset_files/workspaces/settings` 的业务字段（除新增一个迁移设置键）。
- 不在本期提供“向量库维护/重建”UI；重建由启动迁移与补算完成。
- 不保留 LanceDB 兼容代码、数据回读或降级开关；旧目录在首次启动时直接删除。
- 不改变 MCP、托盘、窗口生命周期与前端协议。

### 反目标

- 不能出现“设置了 `embedding_version` 但 SQLite 中查不到向量”的状态。
- 不能让一次断电导致整个检索不可用且无提示。
- 不能把向量写入变回逐条提交。
- 不能为了迁移把向量和元数据拆到两个 SQLite 文件，重新引入跨库一致性问题。

## 3. 方案对比与选择

| 方案 | 做法 | 取舍 |
| --- | --- | --- |
| A. SQLite + `sqlite-vec` | 主库建 `vec0` 表，向量与元数据同库；批量事务写入；KNN + 分区/元数据过滤 | 单库、事务一致、代码量最小；引入一个原生扩展与打包验证；暴力检索在 100k～300k 够用 |
| B. SQLite BLOB + numpy | 向量存普通 BLOB 列，启动加载 numpy 矩阵做暴力检索 | 无原生扩展、打包简单；100k～300k 常驻 200～600 MB 内存，自维护矩阵增删改，相当于自造一层索引 |
| C. 保留 LanceDB，批量写 + 启动自愈 | 每 256 条一次 commit，启动检测损坏后重建 | 改动较小；跨库一致性、manifest 膨胀与 7.7 GB 版本历史问题仍在，长期债不解决 |

**选择 A。** 用户在了解断电损坏与写放大后明确选择迁移。A 用现成轮子覆盖 KNN、元数据过滤和分区；内存占用远低于 B；同时消除跨库一致性问题。

### 已定的实现判断

- 向量与业务元数据**同一个 SQLite 文件**。一次事务、一个 JOIN；不再有 `embedding_version` 与向量分属两库的问题。
- 图片向量表与 caption 向量表都放在主库，均为 `vec0` 虚拟表。
- 使用 `asset_id` 作为 `vec0` 的 TEXT 主键（sqlite-vec 0.1.9 支持）。
- **写入用“同事务先删后插”**。sqlite-vec 0.1.9 不支持 `INSERT OR REPLACE`（TEXT 主键会报 UNIQUE constraint）；`upsert` 在一个事务内先按 id 删除，再插入新行。删除+插入原子提交，失败整体回滚，保留旧向量。
- `workspace_id` 作为 PARTITION KEY，`kind`、`status` 作为 metadata 列；`sqlite-vec` 不支持 `IN`，多 kind/多 workspace 时分别查询后合并。
- KNN 的 `k` 允许任意正整数（内部传入 `max(SEMANTIC_LIMIT, offset + limit)`），不设 200 上限；200 只是 API 单页上限，不是向量查询上限。
- **SQLite 是检索结果的最终权威**。vec0 的 `kind/status` 只用于候选召回；`search_assets` 拿到卡片后会按 `assets` 当前字段再校验 kind/status/workspace，避免旧向量元数据造成误召回。
- 素材重建（包括重新索引失败、缩略图缺失、Spine 渲染失败）时，批量删除其旧图片向量与 caption 向量；能生成新向量则再插入。这样不会留下旧 `kind/status` 或旧图片向量。
- `sqlite-vec` 版本约束 `>=0.1.9,<0.2`，避免 pre-1.0 的破坏性升级。
- 新增设置键 `vector_store_version`，作为“当前向量存储实现版本”；不匹配时删除旧 `lance/` 目录、清空 `embedding_version` 并触发一次全量补算。

## 4. 数据模型

### 4.1 Schema

在 `Database.SCHEMA` 中新增（需要连接已加载 `sqlite-vec`）：

```sql
CREATE VIRTUAL TABLE IF NOT EXISTS asset_vectors USING vec0(
    asset_id TEXT PRIMARY KEY,
    workspace_id TEXT PARTITION KEY,
    kind TEXT,
    status TEXT,
    embedding FLOAT[512] DISTANCE_METRIC=cosine
);

CREATE VIRTUAL TABLE IF NOT EXISTS caption_vectors USING vec0(
    asset_id TEXT PRIMARY KEY,
    workspace_id TEXT PARTITION KEY,
    kind TEXT,
    status TEXT,
    embedding FLOAT[512] DISTANCE_METRIC=cosine
);
```

- 维度固定 512（Chinese-CLIP ViT-B/16）。schema 直接使用字面量 512，不需要单独的维度常量。
- 不建外键（vec0 不支持常规外键级联）。删除素材库、删除素材、caption 迁移时显式删除对应向量；现有调用点都已经在删向量。
- vec0 的 metadata 是严格类型；`workspace_id`/`kind`/`status` 必须写入字符串，不能为 `NULL`。
- `caption_vectors` 与 `asset_vectors` 结构相同，便于复用同一 `VectorStore` 与检索过滤逻辑。

### 4.2 一致性

写入顺序固定为：

1. 计算向量；
2. 在一个事务内删除该批素材的旧图片向量，再插入新向量；
3. 对该批成功素材提交 `embedding_version = EMBEDDING_VERSION`。

因此崩溃只会产生两种状态：

- 向量事务未提交 → `embedding_version` 已由 `save_asset` 置空 → 补算重跑；旧向量可能暂时保留，但会在补算时被删除+插入替换；
- 向量事务已提交、标记未提交 → `embedding_version` 为空 → 补算重跑，删除+插入幂等覆盖。

核心不变量是“不会出现标记已嵌入、向量不存在”。旧向量在补算前可能短暂存在，检索侧用 SQLite 当前字段做最终过滤，不会把它当成新类型/状态返回。本设计不使用 LanceDB，也不需要启动时自愈向量表。

### 4.2.1 重建素材的向量失效

`save_asset` 每次 upsert 都会把 `embedding_version` 与 `vlm_version` 置空。索引流程把本次重建的素材按批处理：

- 该批素材的 id 全部加入 `remove_ids`；
- 能生成缩略图/渲染图的素材计算新向量并插入；
- 缩略图缺失、编码失败、Spine 渲染失败、`status=error` 的素材只删除旧向量，不插入；
- caption 向量同样在该批中删除，等重新标注时再生成。

这样旧向量不会带着旧的 `kind/status` 留在 vec0 中。检索侧仍以 SQLite 的 `assets` 当前值为最终过滤器，形成第二道保护。

原 `_process` 中“文件未变化且已有 `embedding_version` 则跳过编码”的分支实际只覆盖 `status=error` 或 spine 重建场景；前者没有旧向量，后者 `kind=spine` 不满足条件，属于不可达逻辑。本次一并删除，所有重建素材都走“删旧向量 → 能编码则插新向量”。

### 4.3 迁移设置

新增设置键：

```text
vector_store_version = "sqlite-vec-v1"
```

启动时如果设置值不等于当前版本：

- 删除 `data_dir/lance`（旧 LanceDB 目录，派生缓存，损坏也可安全删除；删除失败只记录日志，下次启动重试）；
- 调用 `clear_embedding_versions(db)` 清空全部 `embedding_version`；
- 写入新的版本值；
- 记录日志（素材数量、旧值、释放的目录）；
- 模型就绪后由 `EmbeddingBackfill` 发现 `embedding_version IS NULL`，自动提交 `embedding_backfill` 任务。

该迁移在模型加载之前执行，避免补算任务在清空标记之前拿到旧总数。代码不读取旧 LanceDB 数据，也不保留回滚路径。

## 5. 读写路径

### 5.1 扩展加载

`Database.connect()` 每次建立连接后：

```python
conn.enable_load_extension(True)
sqlite_vec.load(conn)
conn.enable_load_extension(False)
```

- 加载后立即关闭扩展加载能力，避免后续 SQL 再加载任意扩展。
- 如果当前 Python 不支持扩展加载或 `vec0` 加载失败，启动直接失败并给出可执行错误；向量检索是核心能力，不做静默降级。
- `Database.initialize()` 执行 schema 时同样走 `connect()`，因此 `CREATE VIRTUAL TABLE` 可用。

### 5.2 VectorStore

用 `core/vector_store.py` 替换 `core/lancedb_store.py`。对外仍然提供 `VectorRow`、`VectorHit`、`VectorStore`，调用方改动最小：

```python
VectorStore(database: Database, table_name: str = "asset_vectors")
```

- 表名只允许 `asset_vectors` / `caption_vectors` 白名单，避免拼接注入。
- `upsert(rows, remove_ids=())`：一个事务，先 `executemany("DELETE ... WHERE asset_id = ?")`，再 `executemany("INSERT ...")`。`remove_ids` 用于“重建素材但本次不生成新向量”的失效删除；实现时始终把 `rows` 的 id 并入删除集合，避免主键冲突。**不使用 `INSERT OR REPLACE`**：sqlite-vec 0.1.9 的 TEXT 主键不支持。
- `delete(asset_ids)`：一个事务，`executemany("DELETE ... WHERE asset_id = ?")`；空列表直接返回。
- `get_vector(asset_id)`：读取 BLOB 并反序列化为 `list[float]`；不存在返回 `None`。
- `all_vectors()`：返回 `dict[asset_id, list[float]]`，供评估脚本使用；不在 API 热路径。
- 移除 `optimize()`；SQLite 不需要 LanceDB 的 compact。若后续需要，可单独执行 `PRAGMA optimize`，本期不做。
- 所有向量读写失败由调用方按现有策略处理：索引/补算记日志并保持 `embedding_version` 为空；搜索失败记录一次日志并返回空语义结果，关键词检索继续可用。

### 5.3 检索

`search(vector, workspace_ids, kinds, only_ready, limit)`：

- 向量序列化为 BLOB，SQL 形如：

```sql
SELECT asset_id, distance
FROM asset_vectors
WHERE embedding MATCH ?
  AND k = :limit
  AND workspace_id = ?
  AND kind = ?
  AND status = 'ready'
ORDER BY distance
```

- `k` 使用内部校验后的正整数直接拼接；**不设上限**。调用方传入的 `limit` 是 `max(SEMANTIC_LIMIT, offset + limit)`，深分页时可能大于 200；API 单页上限仍是 200，两者不要混淆。
- `workspace_ids` 与 `kinds` 都是集合：分别按 workspace × kind 查询，结果按 `asset_id` 取最高相似度（`1 - distance`），排序后截断到 `limit`。
  - 典型情况 1 个素材库、1～4 种 kind，最多 4 条 KNN 查询。
  - `workspace_ids` 为空集合直接返回 `[]`。
  - `kinds=None` 不按 kind 过滤；`workspace_ids=None` 不按 workspace 过滤。
- `only_ready=True` 时追加 `status = 'ready'`；metadata 等值过滤由 sqlite-vec 在 KNN 内应用。
- 尺寸过滤保持现有做法：在 `search_assets` 中对候选卡片后过滤（当前为 Top 200 语义候选）。不把尺寸写进 vec0。
- **SQLite 最终过滤**：`search_assets` 拿到卡片后，再按 `assets` 当前的 `kind/status/workspace_id` 校验一遍；vec0 的 metadata 只负责召回。这样即使出现过期向量，也不会在结果里暴露错误的类型/状态。
- caption 检索复用同一实现，`table_name="caption_vectors"`。

### 5.4 批量写入

- `IndexPipeline`：
  - 删除单条 `embed_asset(record)`，新增 `embed_assets(records) -> int`。
  - 每一批都执行“删旧向量 + 插新向量”：`remove_ids` 为这批所有重建素材 id，`rows` 为能成功编码的素材；即使模型未就绪或全部编码失败，也会删除旧向量。
  - `_process` 维护本地 `pending` 列表，达到 `EMBED_BATCH_SIZE = 256` 或流程结束时 flush。未 flush 就取消/失败时，这些素材保持空标记，由补算兜底。
  - 单个素材编码失败只记日志并跳过，不中断整批；其旧向量在本批删除。
  - 删除原 `_remove_artifacts` 中的逐条 caption 向量删除；改为在批次中 `caption_vectors.delete(batch_ids)`，避免每素材一次事务。
- `EmbeddingBackfill`：按现有 200 条一批取记录，调用 `embed_assets(batch, invalidate_captions=False)`；成功数用于 `failed = len(batch) - success` 的失败计数。补算只替换图片向量并保留 caption 向量；索引重建会使 caption 向量失效。
- `VlmAnnotateService`：现有 64 条 caption buffer 不变；`caption_vectors.upsert` 现在是一个 SQLite 事务。
- `mark_embedded_many(db, asset_ids, version)`：新增到 `assets_store`，一个事务内 `executemany` 更新。

## 6. 代码改动清单

### 引擎

| 文件 | 改动 |
| --- | --- |
| `core/db.py` | 加载 `sqlite_vec`；schema 增加两张 vec0 表；扩展加载失败时明确报错 |
| `core/vector_store.py` | 新增，替代 `core/lancedb_store.py` |
| `core/lancedb_store.py` | 删除 |
| `core/assets_store.py` | 新增 `mark_embedded_many`；保留 `clear_embedding_versions` 供迁移使用 |
| `app.py` | 构造新 store；lifespan 顺序调整：先执行向量存储迁移（含删除旧 `lance/`），再 `model_manager.start_if_installed()` |
| `config.py` | 移除 `lance_dir` 字段与目录创建 |
| `indexing/pipeline.py` | `embed_asset` → `embed_assets` 批量；重建素材的旧向量/旧 caption 向量批量失效；删除不可达的“复用旧 embedding”分支；移除 `optimize_vectors` 与 finalize 的 optimize 步骤 |
| `indexing/backfill.py` | 按批调用 `embed_assets` |
| `indexing/migrate.py` | caption 迁移改为接收 `caption_vectors`，不再从 `settings.lance_dir` 构造 |
| `vlm/runner.py` | 仅构造参数类型变化，逻辑不变 |
| `pyproject.toml` / `uv.lock` | 移除 `lancedb`、`pyarrow`；新增 `sqlite-vec>=0.1.9,<0.2` |
| `packaging/engine_entry.py` | 无需改动 |
| `scripts/package_app.py` | PyInstaller 增加 `--collect-binaries sqlite_vec`（必要时加 `--collect-data`） |
| `scripts/benchmark_search.py`、`benchmark_caption_retrieval.py`、`classify_facets.py`、`evaluate_search.py` | 改用新的 `VectorStore(database, ...)` |

### 测试

| 文件 | 改动 |
| --- | --- |
| `tests/conftest.py` | `vector_store` fixture 改为 `VectorStore(db)` |
| `tests/test_vector_store.py` | 重写：写入/替换（同 id 二次写入）/删除/过滤/多 kind/多 workspace/排序/读取；`k > 200`；移除 manifest 损坏用例 |
| `tests/test_search.py`、`test_image_query.py`、`test_cleanup.py`、`test_backfill.py` | 构造方式更新；断言保持 |
| `tests/test_db.py` | `vec_version()` 可用；两张 vec0 表随 `Database.initialize()` 创建；扩展加载失败抛出异常 |
| 新增 `tests/test_vector_migration.py` | 首次迁移清空标记、删除旧 `lance/` 并写入版本；第二次启动不重复执行 |
| `tests/test_pipeline.py` | 增加批量写入用例：一批 3 个素材只产生一次向量事务、全部标记成功；编码失败者不标记且旧向量被删除；重建素材的旧 `kind/status` 不会残留在向量表 |

### 文档

- `docs/architecture.md`：数据目录移除 `lance/`；存储职责、检索数据流、一致性与恢复改为 SQLite 向量表；删除全部 LanceDB/optimize 描述。
- `docs/development.md`：依赖安装、已知限制（暴力检索规模、caption 向量不迁移）；删除 LanceDB 相关内容。
- `docs/需求文档和技术方案.md`：技术选型改为 SQLite + sqlite-vec，删除 LanceDB 描述。
- `docs/conventions.md`：技术栈示例中的 LanceDB 改为 sqlite-vec。
- 全仓库 `grep -rn -i -E "lancedb|lance_dir|lance/"` 复核：排除历史 `docs/superpowers/{plans,specs}` 与本设计文档的“迁移背景”段落，不允许残留运行时/文档/脚本引用；`uv.lock` 中不再有 `lancedb`/`lance`/`pyarrow`（pyarrow 如无其他用途一并移除）。
- 本设计文档。

## 7. 性能与容量

- 原始向量：100k × 512 × 4B ≈ 205 MB；300k ≈ 614 MB。加上业务元数据，单库预计 100k 约 300～400 MB，300k 约 0.9～1.2 GB。
- 检索：`sqlite-vec` 暴力扫描；本机 numpy 基准 100k 实测约 40ms；300k 按线性估算约 100ms 量级，仅作数量级参考（512 维，Top 200）。实际检索还要叠加 CLIP 文本编码。
- 写入：100k 素材按 256 条一批，约 390 次事务；`synchronous=FULL` 下每次事务一次 WAL fsync，耗时可接受。相比当前 47,000 次 manifest 提交是数量级改善。
- 不使用 ANN。若未来单库达到百万级且检索延迟不可接受，再评估 `sqlite-vec` 的 ANN 能力或独立向量库；这不在本期范围。

## 8. 迁移与恢复

### 8.1 启动顺序（lifespan）

1. 绑定事件循环；
2. `migrate_vector_store(database, data_dir)`：必要时删除旧 `lance/`、清空 `embedding_version` 并写 `vector_store_version`；
3. `model_manager.start_if_installed()`（就绪后触发 `EmbeddingBackfill`）；
4. 启动 watcher、按设置触发自动扫描。

### 8.2 崩溃恢复

- SQLite 使用 WAL。已提交批次在重启后可见；未提交批次回滚。
- 向量“先删后插”与标记写入是两个事务：崩溃最多导致重复计算；不会出现“标记已嵌入但查不到向量”。
- 如果 SQLite 文件本身损坏，无法从库内恢复；源素材仍在，可通过重新扫描重建。本期不新增 SQLite 损坏自愈逻辑。

### 8.3 LanceDB 清理清单

| 位置 | 处理 |
| --- | --- |
| `engine/assetfinder/core/lancedb_store.py` | 删除 |
| `engine/pyproject.toml`、`engine/uv.lock` | 移除 `lancedb`、`pyarrow`（确认无其他使用） |
| `engine/assetfinder/config.py` | 移除 `lance_dir` 字段与目录创建 |
| `engine/assetfinder/app.py`、`indexing/migrate.py`、`scripts/*` | 改为新 `VectorStore(database, ...)` |
| `engine/tests/*` | 删除 manifest 损坏/LanceDB 用例，改为 SQLite 向量表用例 |
| `build/engine/assetfinder-engine/_internal/lance` | 由 `--clean` 重新打包清除 |
| `engine/.venv/Lib/site-packages/{lance,lancedb,pyarrow}` | 由 `uv sync` 清除 |
| `data_dir/lance` | 首次启动迁移时删除 |
| `docs/architecture.md`、`development.md`、`需求文档和技术方案.md`、`conventions.md` | 改写为 SQLite + sqlite-vec；不再把 LanceDB 作为当前方案 |
| 历史 `docs/superpowers/{plans,specs}` | 作为历史记录保留，不改写；本设计文档记录迁移背景 |

## 9. 测试与验收

### 自动化

```bash
uv sync --project engine
uv run --project engine pytest engine/tests -q
```

必须覆盖：

- `vec_version()` 可用；两张 vec0 表随 `Database.initialize()` 创建。
- 向量写入/同 id 替换/删除/读取/`all_vectors`；写入失败时旧向量与标记保持一致。
- 余弦排序正确；workspace/kind/only_ready 过滤正确；多 kind 合并正确；空 workspace 集合返回空。
- `k > 200` 的深分页查询可用。
- caption 检索复用同一实现，原有 caption 加权用例通过。
- 索引批量写入：一批只写一次向量事务；成功者标记、失败者不标记；重建失败素材的旧向量被删除，旧 `kind/status` 不残留。
- 补算批次：`failed` 计数正确，任务不因单条失败中断。
- 迁移：首次删除旧 `lance/`、清空标记并写版本；第二次幂等。
- 现有 API、图片搜索、相似素材、清理、MCP 相关测试全部通过。

### 本地真实数据验收

1. 当前安装版已停止；旧 `lance/` 已删除（9.5 GB），数据库已备份为 `assetfinder.db.bak-20261215-before-sqlite-vec`。
2. 运行新引擎（开发态或打包态）指向同一数据目录；确认启动日志出现向量存储迁移、`embedding_backfill` 任务启动。
3. 等待补算处理一批素材后，用“大树 / 红色 / 角色”等查询验证结果非空、缩略图正常。
4. 抽查 `asset_vectors` 行数与 `embedding_version` 非空数量一致（允许补算进行中）。
5. 确认 `data_dir` 下不再有 `lance` 目录。

### 打包验收

- 执行 `scripts/package_app.py` 构建引擎；确认 `build/engine/assetfinder-engine/_internal/sqlite_vec/vec0.dll` 存在。
- 用打包后的引擎启动一个临时数据目录，调用 `/api/search` 验证扩展加载和检索。
- 再构建安装包，安装后冒烟：启动、扫描、搜索、图片搜索、MCP `search_assets`。

## 10. 风险与取舍

| 风险 | 处理 |
| --- | --- |
| `sqlite-vec` 仍是 pre-1.0，未来 break | 依赖锁 `>=0.1.9,<0.2`；升级时跑完整测试和真实数据基准 |
| sqlite-vec 0.1.9 的 TEXT 主键不支持 `INSERT OR REPLACE` | 同事务“先 DELETE 再 INSERT”；批量写入与替换用同一路径，测试覆盖同 id 二次写入 |
| PyInstaller 漏收 `vec0.dll` | 打包脚本显式 `--collect-binaries`；打包后必须做一次启动/检索冒烟 |
| 单库体积与 WAL 增长 | 100k～300k 容量可预估；WAL 自动 checkpoint；后续可加 `PRAGMA optimize` 或定期 `VACUUM`，本期不做 |
| 暴力检索在百万级变慢 | 本期明确不支持；到规模再引入 ANN |
| 启动时清空全部 `embedding_version` 导致一次全量重算 | 这是迁移成本；`embedding_backfill` 已有进度、暂停、取消 |
| `kind IN (...)` 不被 vec0 支持 | 按 kind 分别查询后合并，数量可控 |
| 多 workspace 时按 workspace 分别查询 | 素材库数量通常很少；如果未来很多，可改为不分区查询 + 后过滤，届时按实测调整 |
| vec0 metadata 过期导致错误过滤 | 重建素材时批量删除旧向量；检索再用 SQLite 当前 `kind/status/workspace` 做最终过滤 |
| 深分页 `k > 200` | 不设向量查询上限；API 单页仍限 200；测试覆盖 offset 翻页 |

## 11. 留给实现者的判断

- 每批大小：索引 256、补算沿用 200；可根据真实吞吐调整，但要保持“一次事务多行”。
- 是否需要连接复用/线程本地连接：当前 `Database.connect()` 每次新建连接并加载扩展；如果补算吞吐受连接开销影响，再优化，不在本期预设。
- 删除旧 `lance/` 目录的失败处理：启动时在版本判断前先尝试删除，失败只记录日志并继续启动；版本值仍写入、不重复清空 `embedding_version`，下一次启动仅重试删除遗留目录。
- 历史 caption 向量是否补算：本期不做；caption 检索默认关闭，重新标注时会重新生成。
- 迁移日志与活动中心文案的具体措辞。
