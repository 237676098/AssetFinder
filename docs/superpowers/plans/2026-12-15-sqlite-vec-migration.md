# AssetFinder SQLite + sqlite-vec 迁移实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 用主 SQLite 库的 `sqlite-vec` 虚拟表替代 LanceDB，彻底删除 LanceDB 代码、依赖、配置、文档与本地数据，并让现有 10 万级素材库恢复可搜索。

**Architecture:** 图片向量与 caption 向量写入主库的 `asset_vectors` / `caption_vectors` 两张 `vec0` 表；写入按批事务执行“先删后插”，成功后再写 `embedding_version`；检索用 KNN + workspace 分区/kind/status 过滤，最终以 SQLite 的 `assets` 当前字段为准。首次启动迁移删除旧 `lance/`、清空全部 `embedding_version`，由现有 `EmbeddingBackfill` 重算。

**Tech Stack:** Python 3.11、FastAPI、SQLite WAL、`sqlite-vec>=0.1.9,<0.2`、PyInstaller、Electron。

**Spec:** `docs/superpowers/specs/2026-12-15-sqlite-vec-migration-design.md`

## Global Constraints

- `sqlite-vec` 版本约束：`>=0.1.9,<0.2`。完成后 `lancedb`、`pyarrow` 直接依赖必须消失。
- 向量维度固定 512；`EMBEDDING_VERSION = "clip-cn-vit-b-16:1"` 不变。
- 同一 SQLite 文件存储元数据和向量；不创建第二个数据库文件。
- 批量大小：索引 256、补算沿用 200、caption 沿用 64。
- 不引入 ANN 索引；检索保持暴力 KNN。
- 不改变 API、SSE、MCP、前端协议、检索排序与 facet 逻辑。
- 写入顺序固定：向量事务提交成功 → 再写 `embedding_version`。禁止反过来。
- 素材重建时先失效旧向量；编码失败/无缩略图只删不插。
- 除设计文档的迁移背景与历史 `docs/superpowers/{plans,specs}` 外，运行时、脚本、当前文档不得残留 `lance`/`lancedb` 引用。
- Windows 为第一验证平台；打包产物必须包含 `sqlite_vec/vec0.dll`。
- 代码注释与文档使用中文；不保留死代码、不可达分支或废弃说明。
- 当前工作流：在 `master` 上提交并推送 `origin`（与最近提交一致）。每个任务测试通过后提交，然后 `git push origin master`。
- 不要删除 `assetfinder.db`、缩略图、预览、模型或源素材。旧 `lance/` 已由用户确认删除。

## Review Focus

- **断电/强杀落在向量批次中**：已提交向量但没有 `embedding_version` 的素材必须被补算；绝不能出现“有标记、没向量”。测试见 Task 5（写入失败保持标记为空）与 Task 6（补算覆盖）。
- **重新索引失败/状态变化**：素材变成 `error`/`incomplete` 后，旧向量不能继续带着旧 `kind/status` 被召回。测试见 Task 5（重建失败删除旧向量）与 Task 7（SQLite 最终过滤）。
- **深分页**：`offset > 0` 时向量查询的 `k` 会超过 200，必须正常返回，不能被单页 200 的上限截断。测试见 Task 2（`k = 250`）。
- **多素材库/多类型**：`workspace_ids`、`kinds` 是集合，必须分别查询后合并去重。测试见 Task 2。
- **打包后扩展缺失**：`vec0.dll` 未随包分发时，引擎必须在启动阶段明确失败，不能静默返回空结果。测试见 Task 1（加载失败抛出异常）与 Task 10（打包冒烟）。

---

### Task 0: 清理诊断阶段的临时改动并提交设计/计划

**Files:**
- Modify: 无（恢复已提交版本）
- Keep: `engine/assetfinder/core/assets_store.py`（`clear_embedding_versions`）、`engine/tests/test_backfill.py`（对应测试）
- Add: `docs/superpowers/specs/2026-12-15-sqlite-vec-migration-design.md`、`docs/superpowers/plans/2026-12-15-sqlite-vec-migration.md`

**Interfaces:**
- Consumes: 无。
- Produces: 干净的基线；`clear_embedding_versions(db) -> int` 保留给 Task 3 使用。

- [ ] **Step 1: 恢复只包含诊断/自愈改动的文件**

```bash
git checkout -- engine/assetfinder/core/lancedb_store.py engine/assetfinder/app.py engine/tests/test_vector_store.py docs/architecture.md
```

- [ ] **Step 2: 确认保留的改动**

```bash
git status --short
```

Expected: 只剩 `engine/assetfinder/core/assets_store.py`、`engine/tests/test_backfill.py` 修改，以及设计文档/本计划未跟踪。不要恢复这两个文件。

- [ ] **Step 3: 跑基线测试**

Run: `uv run --project engine pytest engine/tests -q`
Expected: 全部通过（LanceDB 依赖仍在）。

- [ ] **Step 4: 提交设计与本计划**

```bash
git add docs/superpowers/specs/2026-12-15-sqlite-vec-migration-design.md docs/superpowers/plans/2026-12-15-sqlite-vec-migration.md
git commit -m "docs: add sqlite-vec migration design and plan"
git push origin master
```

---

### Task 1: 加载 sqlite-vec 并创建向量表

**Files:**
- Modify: `engine/pyproject.toml`
- Modify: `engine/uv.lock`（由 `uv sync` 生成）
- Modify: `engine/assetfinder/core/db.py`
- Test: `engine/tests/test_db.py`

**Interfaces:**
- Consumes: 无。
- Produces: `Database.connect()` 在每次连接时加载 `sqlite-vec`；`Database.initialize()` 创建 `asset_vectors`、`caption_vectors` 两张 `vec0` 表。

- [ ] **Step 1: 添加依赖**

在 `engine/pyproject.toml` 的 `dependencies` 中加入：

```toml
"sqlite-vec>=0.1.9,<0.2",
```

Run: `uv sync --project engine`
Expected: 安装 `sqlite-vec`，`engine/uv.lock` 更新。

- [ ] **Step 2: 写失败测试**

在 `engine/tests/test_db.py` 增加：

```python
import pytest


def test_initialize_creates_vector_tables(tmp_path):
    db = Database(tmp_path / "a.db")
    db.initialize()
    with db.connect() as conn:
        assert conn.execute("select vec_version()").fetchone()[0].startswith("v")
        names = {
            row[0]
            for row in conn.execute(
                "select name from sqlite_master where type = 'table'"
            )
        }
    assert {"asset_vectors", "caption_vectors"} <= names


def test_connect_fails_loudly_when_extension_cannot_load(tmp_path, monkeypatch):
    import assetfinder.core.db as db_module

    def fail(_conn):
        raise RuntimeError("extension load failed")

    monkeypatch.setattr(db_module.sqlite_vec, "load", fail)
    database = Database(tmp_path / "a.db")
    with pytest.raises(RuntimeError, match="extension load failed"):
        with database.connect():
            pass
```

- [ ] **Step 3: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_db.py -q`
Expected: 失败（`vec_version` 不存在 / 表不存在）。

- [ ] **Step 4: 实现扩展加载与 schema**

在 `engine/assetfinder/core/db.py`：

```python
import sqlite_vec


def _load_vector_extension(conn: sqlite3.Connection) -> None:
    if not hasattr(conn, "enable_load_extension"):
        raise RuntimeError("当前 Python 不支持 SQLite 扩展加载，无法使用 sqlite-vec")
    conn.enable_load_extension(True)
    try:
        sqlite_vec.load(conn)
    finally:
        conn.enable_load_extension(False)
```

在 `connect()` 的 `try` 内、`yield conn` 之前调用 `_load_vector_extension(conn)`；确保异常时 `finally: conn.close()` 仍执行。

在 `SCHEMA` 末尾追加：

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

- [ ] **Step 5: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_db.py -q`
Expected: PASS。

- [ ] **Step 6: 跑全量测试**

Run: `uv run --project engine pytest engine/tests -q`
Expected: 全部通过。

- [ ] **Step 7: 提交**

```bash
git add engine/pyproject.toml engine/uv.lock engine/assetfinder/core/db.py engine/tests/test_db.py
git commit -m "feat(engine): load sqlite-vec and create vector tables"
git push origin master
```

---

### Task 2: 实现 SQLite VectorStore

**Files:**
- Create: `engine/assetfinder/core/vector_store.py`
- Modify: `engine/tests/test_vector_store.py`（整体替换为 SQLite 版本）

**Interfaces:**
- Consumes: `Database.connect()`、`asset_vectors`/`caption_vectors`。
- Produces:
  - `VectorRow(asset_id: str, workspace_id: str, kind: str, status: str, vector: list[float])`
  - `VectorHit(asset_id: str, score: float)`
  - `VectorStore(database: Database, table_name: str = "asset_vectors")`
  - `VectorStore.upsert(rows: Sequence[VectorRow], remove_ids: Collection[str] = ()) -> None`
  - `VectorStore.delete(asset_ids: Sequence[str]) -> None`
  - `VectorStore.search(vector: Sequence[float], *, workspace_ids: Collection[str] | None, kinds: Collection[str] | None, only_ready: bool, limit: int) -> list[VectorHit]`
  - `VectorStore.get_vector(asset_id: str) -> list[float] | None`
  - `VectorStore.all_vectors() -> dict[str, list[float]]`

- [ ] **Step 1: 写失败测试**

将 `engine/tests/test_vector_store.py` 替换为：

```python
import pytest

from assetfinder.core.vector_store import VectorRow, VectorStore


def _vector(axis: int) -> list[float]:
    values = [0.0] * 512
    values[axis] = 1.0
    return values


def test_upsert_search_replace_delete_and_get(db):
    store = VectorStore(db)
    store.upsert(
        [
            VectorRow("a", "w1", "image", "ready", _vector(0)),
            VectorRow("b", "w1", "spine", "incomplete", _vector(1)),
        ]
    )
    hits = store.search(
        _vector(0), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10
    )
    assert [hit.asset_id for hit in hits] == ["a", "b"]
    assert hits[0].score > hits[1].score

    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(2))])
    assert store.get_vector("a") == _vector(2)
    assert store.search(
        _vector(1), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10
    )[0].asset_id == "b"
    assert store.search(
        _vector(2), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10
    )[0].asset_id == "a"

    store.delete(["a"])
    assert store.get_vector("a") is None
    assert store.all_vectors() == {"b": _vector(1)}


def test_filters_multiple_kinds_workspaces_and_k_above_200(db):
    store = VectorStore(db)
    store.upsert(
        [
            VectorRow("a", "w1", "image", "ready", _vector(0)),
            VectorRow("b", "w2", "spine", "incomplete", _vector(0)),
            VectorRow("c", "w2", "image", "ready", _vector(1)),
        ]
    )
    assert [
        hit.asset_id
        for hit in store.search(
            _vector(0), workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10
        )
    ] == ["a"]
    assert {
        hit.asset_id
        for hit in store.search(
            _vector(0), workspace_ids=None, kinds={"spine"}, only_ready=False, limit=10
        )
    } == {"b"}
    assert {
        hit.asset_id
        for hit in store.search(
            _vector(0),
            workspace_ids={"w1", "w2"},
            kinds={"image"},
            only_ready=True,
            limit=10,
        )
    } == {"a", "c"}
    assert {
        hit.asset_id
        for hit in store.search(
            _vector(0), workspace_ids=None, kinds=None, only_ready=False, limit=250
        )
    } == {"a", "b", "c"}


def test_empty_workspace_set_and_remove_ids(db):
    store = VectorStore(db)
    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(0))])
    assert store.search(
        _vector(0), workspace_ids=set(), kinds=None, only_ready=False, limit=10
    ) == []
    store.upsert([], remove_ids=["a"])
    assert store.get_vector("a") is None
    assert store.search(
        _vector(0), workspace_ids=None, kinds=None, only_ready=False, limit=10
    ) == []


def test_invalid_table_name_is_rejected(db):
    with pytest.raises(ValueError):
        VectorStore(db, "assets")


def test_search_returns_empty_when_table_is_missing(db):
    store = VectorStore(db)
    store.upsert([VectorRow("a", "w1", "image", "ready", _vector(0))])
    with db.connect() as conn:
        conn.execute("drop table asset_vectors")
    assert store.search(
        _vector(0), workspace_ids=None, kinds=None, only_ready=False, limit=10
    ) == []
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_vector_store.py -q`
Expected: 失败（`assetfinder.core.vector_store` 不存在）。

- [ ] **Step 3: 实现 `core/vector_store.py`**

关键实现约束：

- 表名白名单：`TABLES = {"asset_vectors", "caption_vectors"}`，其他抛 `ValueError`。
- `upsert`：同一 `db.connect()` 事务内：
  1. `ids = set(remove_ids) | {row.asset_id for row in rows}`；
  2. `executemany("delete from {table} where asset_id = ?", ...)`；
  3. `executemany("insert into {table} (asset_id, workspace_id, kind, status, embedding) values (?, ?, ?, ?, ?)", ...)`。
  - 不使用 `INSERT OR REPLACE`。
- 向量序列化用 `sqlite_vec.serialize_float32`；反序列化用 `struct.unpack(f"{len(blob) // 4}f", blob)`。
- `delete(ids)` 等价于 `upsert([], remove_ids=ids)`。
- `search`：
  - `limit = max(1, int(limit))`；`k` 直接写进 SQL（`and k = {limit}`），不设 200 上限。
  - `workspace_ids is None` 时用 `[None]`；空集合返回 `[]`。
  - `kinds is None` 时用 `[None]`；空集合返回 `[]`。
  - 对 `workspace × kind` 组合分别查询：
    ```sql
    select asset_id, distance from {table}
    where embedding match ?
      and k = {limit}
      [and workspace_id = ?]
      [and kind = ?]
      [and status = 'ready']
    order by distance
    ```
  - 结果按 `asset_id` 取最高分：`score = max(score, 1.0 - distance)`，clamp 到 `[0, 1]`。
  - 排序 `(-score, asset_id)`，截断到 `limit`。
  - KNN 执行包在 `try/except Exception` 中：首次失败时记录一次日志（`self._search_error_logged` 置位，后续不再刷屏）并返回 `[]`，让关键词检索继续可用（设计 §5.2）。构造函数中初始化 `self._search_error_logged = False`。
- `all_vectors()`：`select asset_id, embedding from {table}`。
- 不实现 `optimize()`。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_vector_store.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder/core/vector_store.py engine/tests/test_vector_store.py
git commit -m "feat(engine): add sqlite-vec vector store"
git push origin master
```

---

### Task 3: 向量存储迁移（清标记 + 删除旧 lance 目录）

**Files:**
- Modify: `engine/assetfinder/core/vector_store.py`
- Create: `engine/tests/test_vector_migration.py`

**Interfaces:**
- Consumes: `clear_embedding_versions(db)`、`get_str/set_str`、`Database`。
- Produces: `VECTOR_STORE_VERSION = "sqlite-vec-v1"`、`migrate_vector_store(database: Database, data_dir: Path) -> None`。

- [ ] **Step 1: 写失败测试**

```python
from assetfinder.core.assets_store import count_assets_without_embeddings
from assetfinder.core.settings_store import get_str
from assetfinder.core.vector_store import VECTOR_STORE_VERSION, migrate_vector_store
from assetfinder.core.workspaces import add_workspace
from assetfinder.indexing.pipeline import IndexPipeline
from support import scan_workspace_sync


def test_migrate_vector_store_clears_marks_and_removes_legacy(settings, db, sample_tree):
    pipeline = IndexPipeline(db, settings, lambda *_: None)
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    with db.connect() as conn:
        conn.execute("update assets set embedding_version = 'old'")

    legacy = settings.data_dir / "lance"
    legacy.mkdir()
    (legacy / "manifest").write_text("x")

    migrate_vector_store(db, settings.data_dir)

    assert not legacy.exists()
    assert get_str(db, "vector_store_version") == VECTOR_STORE_VERSION
    assert count_assets_without_embeddings(db) == 4

    with db.connect() as conn:
        conn.execute("update assets set embedding_version = 'new'")
    migrate_vector_store(db, settings.data_dir)
    assert count_assets_without_embeddings(db) == 0
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_vector_migration.py -q`
Expected: 失败（函数不存在）。

- [ ] **Step 3: 实现迁移**

在 `core/vector_store.py`：

```python
VECTOR_STORE_VERSION = "sqlite-vec-v1"

def migrate_vector_store(database: Database, data_dir: Path) -> None:
    """升级到 sqlite-vec 时删除旧 LanceDB 目录并触发一次全量补算。"""
    old = get_str(database, "vector_store_version")
    if old == VECTOR_STORE_VERSION:
        return
    legacy = data_dir / "lance"
    if legacy.exists():
        try:
            shutil.rmtree(legacy)
            logger.warning("已删除旧 LanceDB 向量目录：%s", legacy)
        except OSError:
            logger.exception("删除旧 LanceDB 目录失败：%s", legacy)
    cleared = clear_embedding_versions(database)
    set_str(database, "vector_store_version", VECTOR_STORE_VERSION)
    logger.warning(
        "向量存储迁移到 sqlite-vec：版本 %s -> %s，清理 %s 个素材的向量标记",
        old or "none",
        VECTOR_STORE_VERSION,
        cleared,
    )
```

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_vector_migration.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder/core/vector_store.py engine/tests/test_vector_migration.py
git commit -m "feat(engine): migrate vector storage to sqlite-vec"
git push origin master
```

---

### Task 4: 接入新 VectorStore（app/config/migrate/tests）

**Files:**
- Modify: `engine/assetfinder/app.py`
- Modify: `engine/assetfinder/config.py`
- Modify: `engine/assetfinder/indexing/migrate.py`
- Modify: `engine/assetfinder/indexing/pipeline.py:1-30`（仅导入）
- Modify: `engine/assetfinder/search/service.py:1-20`（仅导入）
- Modify: `engine/assetfinder/vlm/runner.py:1-20`（仅导入）
- Modify: `engine/tests/conftest.py`
- Modify: `engine/tests/test_search.py`
- Modify: `engine/tests/test_cleanup.py`
- Modify: `engine/tests/test_image_query.py`
- Modify: `scripts/benchmark_search.py`
- Modify: `scripts/benchmark_caption_retrieval.py`
- Modify: `scripts/classify_facets.py`
- Modify: `scripts/evaluate_search.py`

**Interfaces:**
- Consumes: `VectorStore(database, table_name="asset_vectors")`、`migrate_vector_store(database, data_dir)`。
- Produces: `app.state.vectors` / `app.state.caption_vectors` 使用 SQLite store；`migrate_no_name_caption(db, caption_vectors)`。

- [ ] **Step 1: 更新 app 构造与 lifespan**

- `create_app`：
  ```python
  vectors = VectorStore(database)
  caption_vectors = VectorStore(database, "caption_vectors")
  ```
- lifespan：
  ```python
  database = app.state.database
  migrate_vector_store(database, app.state.settings.data_dir)
  app.state.model_manager.start_if_installed()
  ...
  migrate_no_name_caption(database, app.state.caption_vectors)
  ```
- `app.py` 基线已由 Task 0 恢复；只改 store 构造与 lifespan 顺序。

- [ ] **Step 2: 移除 `lance_dir`**

`config.py` 删除 `lance_dir` 字段、`lance_dir=data_dir / "lance"` 与目录创建列表中的对应项。

- [ ] **Step 3: 更新 caption 迁移签名**

```python
def migrate_no_name_caption(db: Database, caption_vectors=None) -> None:
    ...
    if changed_ids and caption_vectors is not None:
        caption_vectors.delete(changed_ids)
```

删除 `Settings` 与 `lancedb_store` 导入。

- [ ] **Step 4: 更新导入与 fixture**

- `pipeline.py`：`from ..core.vector_store import VectorRow`
- `search/service.py`：`from ..core.vector_store import VectorStore`
- `vlm/runner.py`：`from ..core.vector_store import VectorRow`
- `tests/conftest.py`：
  ```python
  from assetfinder.core.vector_store import VectorStore

  @pytest.fixture
  def vector_store(db):
      return VectorStore(db)
  ```
- `tests/test_search.py`：`from assetfinder.core.vector_store import VectorRow, VectorStore`；`captions = VectorStore(db, "caption_vectors")`。
- `tests/test_cleanup.py`、`tests/test_image_query.py`：导入改为 `assetfinder.core.vector_store`。
- `scripts/benchmark_search.py`：`vectors = VectorStore(db)`；`captions = VectorStore(db, "caption_vectors")`。
- `scripts/benchmark_caption_retrieval.py`、`scripts/classify_facets.py`、`scripts/evaluate_search.py`：`VectorStore(db)`。
- 删除 `settings.lance_dir` 前确认这四个脚本不再引用它。

- [ ] **Step 5: 跑全量测试**

Run: `uv run --project engine pytest engine/tests -q`
Expected: 全部通过。此时 app 已使用 SQLite 向量表，但 pipeline 仍是逐素材写入。

- [ ] **Step 6: 提交**

```bash
git add engine/assetfinder/app.py engine/assetfinder/config.py engine/assetfinder/indexing/migrate.py engine/assetfinder/indexing/pipeline.py engine/assetfinder/search/service.py engine/assetfinder/vlm/runner.py engine/tests/conftest.py engine/tests/test_search.py engine/tests/test_cleanup.py engine/tests/test_image_query.py scripts/benchmark_search.py scripts/benchmark_caption_retrieval.py scripts/classify_facets.py scripts/evaluate_search.py
git commit -m "feat(engine): wire sqlite-vec store into app"
git push origin master
```

---

### Task 5: 索引批量写入与旧向量失效

**Files:**
- Modify: `engine/assetfinder/indexing/pipeline.py`
- Modify: `engine/assetfinder/core/assets_store.py`
- Modify: `engine/tests/test_pipeline.py`

**Interfaces:**
- Consumes: `VectorStore.upsert(rows, remove_ids=())`。
- Produces:
  - `EMBED_BATCH_SIZE = 256`
  - `IndexPipeline.embed_assets(records: Sequence[AssetRecord]) -> int`
  - `mark_embedded_many(db: Database, asset_ids: Sequence[str], version: str) -> None`
  - 临时保留 `IndexPipeline.embed_asset(record) -> bool` 与 `optimize_vectors()`（兼容尚未改批量的补算；Task 6 删除）。

- [ ] **Step 1: 写失败测试**

在 `engine/tests/test_pipeline.py` 顶部补：

```python
from assetfinder.search.embedder import EMBEDDING_VERSION
from support import scan_workspace_sync
```

并增加：

```python
def test_batch_embedding_writes_once(
    settings, db, sample_tree, fake_embedder, vector_store, monkeypatch
):
    pipeline = IndexPipeline(
        db,
        settings,
        lambda *_: None,
        vectors=vector_store,
        embedder=fake_embedder,
    )
    ws = add_workspace(db, str(sample_tree))
    calls = []
    original = vector_store.upsert

    def spy(rows, remove_ids=()):
        calls.append((len(rows), list(remove_ids)))
        return original(rows, remove_ids=remove_ids)

    monkeypatch.setattr(vector_store, "upsert", spy)
    scan_workspace_sync(pipeline, db, ws.id)

    assert len(calls) == 1
    assert calls[0][0] == 4
    assert len(calls[0][1]) == 4
    with db.connect() as conn:
        versions = [row[0] for row in conn.execute("select embedding_version from assets")]
    assert versions and all(version == EMBEDDING_VERSION for version in versions)


def test_reindex_error_removes_stale_vector(
    settings, db, sample_tree, fake_embedder, vector_store
):
    pipeline = IndexPipeline(
        db,
        settings,
        lambda *_: None,
        vectors=vector_store,
        embedder=fake_embedder,
    )
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    target_id = asset_id(ws.id, sample_tree / "a.png")
    assert vector_store.get_vector(target_id) is not None

    (sample_tree / "a.png").write_bytes(b"not an image")
    scan_workspace_sync(pipeline, db, ws.id)

    assert vector_store.get_vector(target_id) is None
    with db.connect() as conn:
        row = conn.execute(
            "select status, embedding_version from assets where id = ?", (target_id,)
        ).fetchone()
    assert row["status"] == "error"
    assert row["embedding_version"] is None
    assert len(vector_store.all_vectors()) == 3


def test_vector_write_failure_keeps_mark_null(
    settings, db, sample_tree, fake_embedder, vector_store, monkeypatch
):
    pipeline = IndexPipeline(
        db,
        settings,
        lambda *_: None,
        vectors=vector_store,
        embedder=fake_embedder,
    )
    ws = add_workspace(db, str(sample_tree))
    scan_workspace_sync(pipeline, db, ws.id)
    target_id = asset_id(ws.id, sample_tree / "b.jpg")

    Image.new("RGB", (64, 64), "green").save(sample_tree / "b.jpg")

    def fail(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(vector_store, "upsert", fail)
    scan_workspace_sync(pipeline, db, ws.id)

    with db.connect() as conn:
        row = conn.execute(
            "select embedding_version from assets where id = ?", (target_id,)
        ).fetchone()
    assert row["embedding_version"] is None
```

同时更新已有两个用例：

```python
def test_scan_reports_current_item_and_step(...):
    ...
    def slow_embed(records):
        reached.set()
        release.wait(2)
        return 0

    monkeypatch.setattr(pipeline, "embed_assets", slow_embed)
    monkeypatch.setattr("assetfinder.indexing.pipeline.EMBED_BATCH_SIZE", 1)
```

`test_scan_can_be_canceled` 同样改为 `embed_assets` 与 `EMBED_BATCH_SIZE = 1`。

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_pipeline.py -q`
Expected: 失败（`embed_assets`/`EMBED_BATCH_SIZE` 不存在）。

- [ ] **Step 3: 实现 `mark_embedded_many`**

在 `core/assets_store.py`：

```python
def mark_embedded_many(db: Database, asset_ids: Sequence[str], version: str) -> None:
    if not asset_ids:
        return
    with db.connect() as conn:
        conn.executemany(
            "update assets set embedding_version = ? where id = ?",
            [(version, asset_id) for asset_id in asset_ids],
        )
```

删除已无调用方的单条 `mark_embedded`。

- [ ] **Step 4: 实现批量 `embed_assets`**

在 `IndexPipeline`：

```python
EMBED_BATCH_SIZE = 256

def embed_assets(self, records: Sequence[AssetRecord]) -> int:
    if self._vectors is None:
        return 0
    rows: list[VectorRow] = []
    if self.embedder_ready:
        for record in records:
            if not record.thumbnail_key:
                continue
            thumbnail = self._settings.thumbnails_dir / record.thumbnail_key
            if not thumbnail.is_file():
                continue
            try:
                with Image.open(thumbnail) as image:
                    vector = self._embedder.encode_image(image.convert("RGB"))
            except Exception:
                logger.exception("资产向量化失败：%s", record.primary_path)
                continue
            rows.append(
                VectorRow(
                    record.id,
                    record.workspace_id,
                    record.kind,
                    record.status,
                    vector,
                )
            )
    remove_ids = [record.id for record in records]
    try:
        self._vectors.upsert(rows, remove_ids=remove_ids)
    except Exception:
        logger.exception("向量批量写入失败：%s 条", len(records))
        return 0
    if self._caption_vectors is not None:
        try:
            self._caption_vectors.delete(remove_ids)
        except Exception:
            logger.exception("caption 向量清理失败：%s 条", len(remove_ids))
    mark_embedded_many(self._db, [row.asset_id for row in rows], EMBEDDING_VERSION)
    return len(rows)
```

本任务暂时保留两个兼容方法，供尚未改批量的 `EmbeddingBackfill` 使用；Task 6 会删除：

```python
def embed_asset(self, record: AssetRecord) -> bool:
    """临时兼容补算的逐条调用；Task 6 改为批量后删除。"""
    return self.embed_assets([record]) == 1

def optimize_vectors(self) -> None:
    """SQLite 不需要 compact；Task 6 删除。"""
```

- [ ] **Step 5: 在 `_process` 中批量 flush**

- 在循环内维护 `pending: list[AssetRecord] = []`。
- `save_asset` 成功后（`failure is None` 与否都）执行：
  ```python
  pending.append(record)
  if len(pending) >= EMBED_BATCH_SIZE:
      task.set_step("embed")
      self.embed_assets(pending)
      pending.clear()
  ```
- 循环结束后 flush 剩余：
  ```python
  if pending:
      task.set_step("embed")
      self.embed_assets(pending)
  ```
- 删除原 `unchanged and current.embedding_version` 复用分支；所有重建素材都进入 pending。
- `_finalize` 删除 `optimize_vectors` 步骤与 `optimize` 相关代码。
- `_remove_artifacts` 删除逐条 `caption_vectors.delete`（改由批次处理）。

- [ ] **Step 6: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_pipeline.py engine/tests/test_backfill.py -q`
Expected: PASS。

- [ ] **Step 7: 跑全量测试**

Run: `uv run --project engine pytest engine/tests -q`
Expected: 全部通过。

- [ ] **Step 8: 提交**

```bash
git add engine/assetfinder/indexing/pipeline.py engine/assetfinder/core/assets_store.py engine/tests/test_pipeline.py
git commit -m "perf(engine): batch vector writes and invalidate stale vectors"
git push origin master
```

---

### Task 6: 补算改批量

**Files:**
- Modify: `engine/assetfinder/indexing/backfill.py`
- Modify: `engine/assetfinder/indexing/pipeline.py`（删除临时兼容方法）
- Modify: `engine/tests/test_backfill.py`

**Interfaces:**
- Consumes: `IndexPipeline.embed_assets(records) -> int`。
- Produces: 补算每批 200 条只调用一次 `embed_assets`；删除 Task 5 的临时 `embed_asset` / `optimize_vectors` 兼容方法。

- [ ] **Step 1: 更新失败用例并新增批量用例**

`test_backfill_skips_failed_items_without_looping`：

```python
def embed_assets(records):
    attempted.extend(record.id for record in records)
    return len(records) - 1

monkeypatch.setattr(pipeline, "embed_assets", embed_assets)
```

新增：

```python
def test_backfill_embeds_each_batch_once(
    settings, db, sample_tree, task_center, fake_embedder, vector_store, monkeypatch
):
    pipeline, _ = _seed(settings, db, sample_tree, vector_store)
    pipeline.set_embedder(fake_embedder)
    calls = []

    def embed_assets(records):
        calls.append(len(records))
        return len(records)

    monkeypatch.setattr(pipeline, "embed_assets", embed_assets)
    ctx = EmbeddingBackfill(db, pipeline, task_center).request()
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 10)
    assert calls == [4]


def test_backfill_rewrites_vector_when_mark_is_null(
    settings, db, sample_tree, task_center, fake_embedder, vector_store
):
    from assetfinder.core.assets_store import list_assets_of_workspace
    from assetfinder.core.vector_store import VectorRow

    pipeline, ws = _seed(settings, db, sample_tree, vector_store)
    pipeline.set_embedder(fake_embedder)
    with db.connect() as conn:
        conn.execute("update assets set embedding_version = 'x'")
    asset = next(a for a in list_assets_of_workspace(db, ws.id) if a.kind == "image")
    stale = [0.0] * 512
    stale[7] = 1.0
    vector_store.upsert([VectorRow(asset.id, ws.id, asset.kind, asset.status, stale)])
    with db.connect() as conn:
        conn.execute(
            "update assets set embedding_version = null where id = ?", (asset.id,)
        )

    ctx = EmbeddingBackfill(db, pipeline, task_center).request()
    assert ctx is not None
    assert task_center.wait_until_terminal(ctx.id, 10)

    assert vector_store.get_vector(asset.id) == fake_embedder.default
    with db.connect() as conn:
        mark = conn.execute(
            "select embedding_version from assets where id = ?", (asset.id,)
        ).fetchone()[0]
    assert mark is not None
```

说明：顶部的 `from assetfinder.core.assets_store import ...` 需要补上 `list_assets_of_workspace`，并新增 `from assetfinder.core.vector_store import VectorRow`；上面用例里的局部导入可改为模块级导入。

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_backfill.py -q`
Expected: 失败（`embed_assets` 断言不匹配）。

- [ ] **Step 3: 实现批量补算**

`_run` 中把逐条 `embed_asset` 替换为：

```python
for record in batch:
    task.checkpoint()
    task.set_item(record.display_name)
task.set_step("embed")
embedded = self._pipeline.embed_assets(batch)
for _ in batch:
    task.advance()
for _ in range(len(batch) - embedded):
    task.add_failed()
done += len(batch)
after_id = batch[-1].id
```

删除 `optimize_vectors` 调用，并从 `IndexPipeline` 删除 Task 5 保留的 `embed_asset` 与 `optimize_vectors` 两个临时方法。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_backfill.py engine/tests/test_pipeline.py -q`
Expected: PASS。

- [ ] **Step 5: 跑全量测试**

Run: `uv run --project engine pytest engine/tests -q`
Expected: 全部通过。

- [ ] **Step 6: 提交**

```bash
git add engine/assetfinder/indexing/backfill.py engine/assetfinder/indexing/pipeline.py engine/tests/test_backfill.py
git commit -m "perf(engine): batch embedding backfill writes"
git push origin master
```

---

### Task 7: 检索以 SQLite 当前字段做最终过滤

**Files:**
- Modify: `engine/assetfinder/search/service.py`
- Modify: `engine/tests/test_search.py`

**Interfaces:**
- Consumes: `AssetCard.kind/status/workspace_id`。
- Produces: `_matches_filters(filters: SearchFilters, card: AssetCard) -> bool`，语义检索候选在评分前统一过滤。

- [ ] **Step 1: 写失败测试**

在 `engine/tests/test_search.py` 增加：

```python
def test_stale_vector_status_is_filtered_by_assets(
    settings, db, sample_tree, fake_embedder, vector_store
):
    _, ids = _seed_vectors(settings, db, vector_store, sample_tree)
    with db.connect() as conn:
        conn.execute("update assets set status = 'error' where id = ?", (ids["a"],))
    fake_embedder.text_vectors["蓝色"] = _basis(0)

    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest("蓝色", None, 0.0, SearchFilters(only_ready=True), limit=10, offset=0),
    )
    assert all(item.id != ids["a"] for item in page.items)


def test_stale_vector_kind_is_filtered_by_assets(
    settings, db, sample_tree, fake_embedder, vector_store
):
    _, ids = _seed_vectors(settings, db, vector_store, sample_tree)
    with db.connect() as conn:
        conn.execute("update assets set kind = 'spine' where id = ?", (ids["b"],))
    fake_embedder.text_vectors["蓝色"] = _basis(1)

    page = search_assets(
        db,
        vector_store,
        fake_embedder,
        SearchRequest(
            "蓝色",
            None,
            0.0,
            SearchFilters(kinds=frozenset({"image"})),
            limit=10,
            offset=0,
        ),
    )
    assert all(item.id != ids["b"] for item in page.items)
```

- [ ] **Step 2: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_search.py -q`
Expected: 两个新用例失败（旧向量仍被召回）。

- [ ] **Step 3: 实现最终过滤**

在 `search/service.py` 增加：

```python
def _matches_filters(filters: SearchFilters, card: AssetCard) -> bool:
    if filters.kinds and card.kind not in filters.kinds:
        return False
    if filters.workspace_id is not None and card.workspace_id != filters.workspace_id:
        return False
    if filters.only_ready and card.status != "ready":
        return False
    return _matches_size(filters, card)
```

语义路径：

```python
cards = {
    asset_id: card
    for asset_id, card in get_asset_cards(db, candidates).items()
    if _matches_filters(request.filters, card)
}
```

删除原来的单独尺寸过滤块。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_search.py engine/tests/test_image_query.py -q`
Expected: PASS。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder/search/service.py engine/tests/test_search.py
git commit -m "fix(engine): filter semantic results by current asset metadata"
git push origin master
```

---

### Task 8: 删除 LanceDB 代码与依赖

**Files:**
- Delete: `engine/assetfinder/core/lancedb_store.py`
- Modify: `engine/pyproject.toml`
- Modify: `engine/uv.lock`（由 `uv sync` 生成）
- Modify: 任何仍导入 `lancedb_store` 的测试/模块

**Interfaces:**
- Consumes: `VectorStore(Database, table_name)`。
- Produces: 运行时、脚本、测试中不再有 LanceDB 引用。

- [ ] **Step 1: 找出全部残留**

Run: `grep -rn -E "lancedb|lancedb_store|lance_dir|pyarrow" engine scripts --include=*.py --include=*.toml`
Expected: 只剩 `engine/assetfinder/core/lancedb_store.py` 自身与 `pyproject.toml` 依赖行。

- [ ] **Step 2: 删除旧模块并从依赖移除**

```bash
git rm engine/assetfinder/core/lancedb_store.py
```

`engine/pyproject.toml` 删除：

```toml
"lancedb>=0.17",
"pyarrow>=18",
```

Run: `uv sync --project engine`
Expected: `lancedb` 从 `uv.lock` 与 venv 移除。

- [ ] **Step 3: 验证依赖已移除**

Run: `uv run --project engine python -c "import lancedb"`
Expected: `ModuleNotFoundError`。

- [ ] **Step 4: 复核运行时引用**

Run: `grep -rn -E "lancedb|lancedb_store|lance_dir" engine scripts --include=*.py --include=*.toml`
Expected: 无输出。

- [ ] **Step 5: 跑全量测试**

Run: `uv run --project engine pytest engine/tests -q`
Expected: 全部通过。

- [ ] **Step 6: 提交**

```bash
git add -A engine scripts
git commit -m "refactor(engine): remove LanceDB dependency"
git push origin master
```

---

### Task 9: 更新当前文档，删除 LanceDB 描述

**Files:**
- Modify: `docs/architecture.md`
- Modify: `docs/development.md`
- Modify: `docs/需求文档和技术方案.md`
- Modify: `docs/conventions.md`（第 6 行技术栈示例中的 LanceDB 改为 sqlite-vec）
- 检查: 其他当前文档

**Interfaces:**
- Consumes: 已实现的 SQLite + sqlite-vec 行为。
- Produces: 当前文档只描述 SQLite 向量表；历史 `docs/superpowers/{plans,specs}` 保留。

- [ ] **Step 1: 列出当前文档中的 LanceDB 引用**

Run: `grep -rn -i -E "lancedb|lance_dir|lance/" docs/architecture.md docs/development.md docs/需求文档和技术方案.md docs/conventions.md`
Expected: 列出数据目录、存储职责、索引 finalize、检索、VLM、错误处理、依赖、已知限制等位置。

- [ ] **Step 2: 改写 `docs/architecture.md`**

至少覆盖：

- 数据目录表：移除 `lance/`；SQLite 说明含 `asset_vectors`/`caption_vectors`。
- 存储职责：SQLite 同时存元数据与向量；删除 LanceDB 段落；说明 `vec0`、cosine、workspace 分区、kind/status 元数据。
- 索引数据流：批量向量写入；删除 `optimize`。
- 检索数据流：SQLite KNN；删除 LanceDB 过滤描述；说明 SQLite 最终过滤。
- VLM：caption 向量写入 `caption_vectors`；`caption_mode=off` 不变。
- 一致性与恢复：先写向量再写 `embedding_version`；删旧 `lance/`；不再有 LanceDB 自愈。

- [ ] **Step 3: 改写 `docs/development.md` 并修正 `docs/conventions.md`**

- 依赖：`sqlite-vec`；删除 LanceDB/pyarrow。
- 打包：说明 `--collect-binaries sqlite_vec` 与 `vec0.dll`。
- 已知限制：暴力检索适合 10 万～30 万；百万级再评估 ANN；旧 `lance/` 首次迁移自动删除；历史 caption 向量不迁移。
- `docs/conventions.md` 第 6 行技术栈示例中的 `LanceDB` 改为 `sqlite-vec`。

- [ ] **Step 4: 改写 `docs/需求文档和技术方案.md`**

把技术选型中的 LanceDB 描述替换为 SQLite + sqlite-vec，保留产品需求与验收标准。只改当前方案，不改历史决策记录。

- [ ] **Step 5: 复核**

Run: `grep -rn -i -E "lancedb|lance_dir|lance/" docs --include=*.md | grep -v "docs/superpowers/"`
Expected: 无输出（`docs/superpowers` 历史与迁移设计除外；该模式避开 `pylance`、`balanced` 等误报）。

- [ ] **Step 6: 提交**

```bash
git add docs
git commit -m "docs: describe sqlite-vec vector storage"
git push origin master
```

---

### Task 10: 打包验证

**Files:**
- Modify: `scripts/package_app.py`
- 产物：`build/engine/assetfinder-engine/`、`desktop/dist/AssetFinder-<version>-setup.exe`

**Interfaces:**
- Consumes: `sqlite_vec` Python 包与 `vec0.dll`。
- Produces: 可安装的新版本，扩展随包分发。

- [ ] **Step 1: PyInstaller 收集扩展二进制**

在 `build_engine()` 的参数中加入：

```python
"--collect-binaries",
"sqlite_vec",
```

若冒烟时提示找不到 `vec0`，再补 `--collect-data sqlite_vec`。

- [ ] **Step 2: 构建引擎与安装包**

Run: `uv run --project engine python scripts/package_app.py`
Expected: 成功生成 `build/engine/assetfinder-engine/` 与 `desktop/dist/AssetFinder-*.exe`。

- [ ] **Step 3: 确认 DLL 存在**

Run: `ls build/engine/assetfinder-engine/_internal/sqlite_vec/vec0.dll`
Expected: 文件存在。

- [ ] **Step 4: 打包引擎冒烟**

用临时数据目录启动打包后的引擎：

```powershell
$env:ASSETFINDER_DATA_DIR = "$env:TEMP\af-sqlite-vec-smoke"
$env:ASSETFINDER_TOKEN = "smoke"
$env:ASSETFINDER_PORT = "8799"
$p = Start-Process -PassThru "build\engine\assetfinder-engine\assetfinder-engine.exe"
$ok = $false
for ($i = 0; $i -lt 30; $i++) {
  try {
    Invoke-RestMethod "http://127.0.0.1:8799/api/session?token=smoke" | Out-Null
    $ok = $true
    break
  } catch {
    Start-Sleep -Seconds 1
  }
}
if (-not $ok) { throw "engine did not start" }
Stop-Process -Id $p.Id -Force
```

Expected：`/api/session` 返回 200；`$env:TEMP\af-sqlite-vec-smoke\assetfinder.db` 存在。若启动失败或接口无响应，先检查是否漏收 `vec0.dll`。

- [ ] **Step 5: 安装新版本**

```powershell
Get-Process -Name AssetFinder, assetfinder-engine -ErrorAction SilentlyContinue | Stop-Process -Force
$installer = Get-ChildItem "desktop\dist\AssetFinder-*-setup.exe" | Select-Object -First 1
Start-Process -Wait -FilePath $installer.FullName -ArgumentList "/S"
```

Expected：安装完成，`%LOCALAPPDATA%\Programs\AssetFinder\AssetFinder.exe` 为新版本。

- [ ] **Step 6: 提交打包脚本**

```bash
git add scripts/package_app.py
git commit -m "build(engine): bundle sqlite-vec extension"
git push origin master
```

---

### Task 11: 真实数据迁移与验收

**Files:**
- 只读验证；除必要文档外不改代码。
- 数据目录：`%APPDATA%\assetfinder-desktop`（当前已停止；`lance/` 已删除；备份 `assetfinder.db.bak-20261215-before-sqlite-vec`）。

**Interfaces:**
- Consumes: 新安装版引擎。
- Produces: 真实素材库恢复语义检索；补算任务持续运行。

- [ ] **Step 1: 启动新安装版**

```powershell
Get-Process -Name AssetFinder, assetfinder-engine -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Process "$env:LOCALAPPDATA\Programs\AssetFinder\AssetFinder.exe"
```

Expected：应用启动；`%APPDATA%\assetfinder-desktop\logs\engine.log` 出现“向量存储迁移到 sqlite-vec”。

- [ ] **Step 2: 确认迁移与补算**

- `%APPDATA%\assetfinder-desktop\lance` 不存在。
- 读取 `engine-runtime.json` 获取 `baseUrl`/`token`。
- 轮询 `GET /api/activity?token=...`，确认存在 `embedding_backfill`，且 `done > 0`（等待模型加载后开始）。

- [ ] **Step 3: 验证检索**

```bash
curl -s -X POST "<baseUrl>/api/search?token=<token>" \
  -H "Content-Type: application/json" \
  -d '{"query":"大树","limit":5}'
```

Expected：`total > 0` 且 `items` 非空（补算进行中即可，不要求全库完成）。再用“红色”“角色”抽查。

- [ ] **Step 4: 抽查一致性**

- `GET /api/activity` 的补算进度持续增长。
- 补算完成后，`embedding_version IS NOT NULL` 的数量与 `asset_vectors` 行数一致（允许扫描新增素材造成的短暂差异）。
- `data_dir` 下无 `lance`。

- [ ] **Step 5: 保持应用运行**

10 万级素材的全量补算可能持续较长时间；把应用留在后台运行，让 `embedding_backfill` 和索引扫描继续。最终报告补算进度与查询结果，不等待全库完成。

---

## 自检记录

- Spec 覆盖：向量表/扩展（Task 1）、VectorStore 与先删后插、k 上限、多过滤（Task 2）、迁移与删旧目录（Task 3）、接线（Task 4）、批量写与旧向量失效（Task 5）、批量补算（Task 6）、SQLite 最终过滤（Task 7）、LanceDB 清除（Task 8）、文档（Task 9）、打包（Task 10）、真实数据（Task 11）。
- Review Focus 对应的测试分别在 Task 5、Task 7、Task 2、Task 2、Task 1/10。
- 类型与命名一致：`VectorStore`、`VectorRow`、`upsert(rows, remove_ids=())`、`embed_assets(records) -> int`、`mark_embedded_many`、`migrate_vector_store(database, data_dir)`、`migrate_no_name_caption(db, caption_vectors)`。
