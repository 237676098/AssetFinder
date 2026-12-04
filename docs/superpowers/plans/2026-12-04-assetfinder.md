# AssetFinder 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付一个可本地运行的资产检索桌面应用：目录增量索引、中文语义搜索、以图搜图、APNG/Spine 预览。

**Architecture:** Electron + React 渲染界面，Python FastAPI 侧车负责扫描/解析/向量/检索；回环 HTTP + SSE 通信，SQLite 存元数据，LanceDB 存向量，Chinese-CLIP 提供图文向量。

**Tech Stack:** Python 3.11 / FastAPI / Pillow / watchdog / LanceDB / PyTorch + cn-clip；Electron / React 18 / TypeScript / Vite / Ant Design 5 / TanStack Query。

**Spec:** `docs/superpowers/specs/2026-12-04-assetfinder-design.md`

## Global Constraints

- Python >= 3.11，Node >= 22，pnpm 为前端包管理器；引擎依赖由 `uv` 管理。
- 引擎仅绑定 `127.0.0.1`；所有 `/api/*`（含 SSE）必须校验每次启动随机生成的 token，header 或查询参数皆可；CORS 放开源、不启用 credentials。
- 运行时除“用户主动下载模型”外不得访问外网。
- 默认 CPU 推理；不得假设用户有 GPU。
- 任何流程都不得删除用户的源文件；只清理索引、缩略图、向量。
- 中文 UI 文案；代码标识符用英文；错误信息可读、可行动。
- 后端数据结构以本文 Interfaces 给出的签名为准；后续任务不得改名字。
- 文档先行：Task 1 先落地 `docs/architecture.md`、`docs/conventions.md`、`docs/development.md`。
- 可读性优先；一个模块只做一类事；不留废弃代码与错误注释。
- 提交遵循 Conventional Commits；每个任务独立提交。

## Review Focus

以下输入/条件没有专属于某个需求条目，但最可能伤到真实用户；对应测试已在拥有该代码的任务中列出：

1. 大目录与高频写入：扫描/索引不得阻塞搜索，watchdog 事件必须防抖合并（Task 6、12）。
2. 中文两字关键词（“木箱”）与文件名精确匹配：LIKE 混合检索必须命中（Task 9）。
3. 路径越界与符号链接：预览接口只能读 workspace 内文件；扫描不跟随符号链接（Task 4、6）。
4. 模型缺失、下载中断、哈希不符：必须降级可用且能恢复（Task 7、8、11）。
5. 损坏/超大/非图片文件与 APNG 解码异常：单资产失败不得中断整批索引（Task 5、6）。

---

### Task 1: 引擎骨架、配置、数据库与规范文档

**Files:**
- Create: `docs/architecture.md`
- Create: `docs/conventions.md`
- Create: `docs/development.md`
- Create: `.gitignore`
- Create: `engine/pyproject.toml`
- Create: `engine/assetfinder/__init__.py`
- Create: `engine/assetfinder/config.py`
- Create: `engine/assetfinder/__main__.py`
- Create: `engine/assetfinder/app.py`
- Create: `engine/assetfinder/api/__init__.py`
- Create: `engine/assetfinder/api/deps.py`
- Create: `engine/assetfinder/api/session.py`
- Create: `engine/assetfinder/core/__init__.py`
- Create: `engine/assetfinder/core/db.py`
- Create: `engine/tests/conftest.py`（共享 `settings`、`db` fixture）
- Test: `engine/tests/test_session.py`
- Test: `engine/tests/test_db.py`

**Interfaces:**
- Produces: `Settings` dataclass：`data_dir/db_path/lance_dir/thumbnails_dir/previews_dir/models_dir/tmp_dir: Path`、`token: str`、`port: int`、`version: str = "0.1.0"`。
- Produces: `load_settings() -> Settings`（读 `ASSETFINDER_DATA_DIR`、`ASSETFINDER_TOKEN`、`ASSETFINDER_PORT`，缺省为 `Path.home()/AssetFinder`、空 token、`0`）。
- Produces: `Database(path: Path)`，`initialize() -> None`，`connect()` 为上下文管理器并提交/回滚/关闭。
- Produces: `create_app(settings: Settings) -> FastAPI`。
- Produces: `require_token(request: Request) -> None` FastAPI 依赖；`get_token(request) -> str | None` 先读 `X-AssetFinder-Token`，再读 `token` 查询参数。
- Produces endpoint: `GET /api/session -> {"version": str, "model": {"status": "missing"}}`。

- [ ] **Step 1: 写规范与开发文档**

`docs/architecture.md` 覆盖：进程边界、HTTP/SSE、数据目录、SQLite/LanceDB 职责、索引与检索数据流、安全边界。
`docs/conventions.md` 覆盖：Python/TS 命名、模块边界（api 薄、业务在模块）、错误类型、日志、测试命名、提交信息。
`docs/development.md` 覆盖：环境要求、`uv sync --project engine`、`pnpm install`、启动命令、测试命令、模型放置路径、数据目录。

- [ ] **Step 2: 写失败测试**

`engine/tests/test_session.py`:

```python
def test_session_requires_token(settings):
    client = TestClient(create_app(settings))
    assert client.get("/api/session").status_code == 401

def test_session_returns_version(settings):
    client = TestClient(create_app(settings))
    r = client.get("/api/session", headers={"X-AssetFinder-Token": settings.token})
    assert r.status_code == 200
    assert r.json()["version"] == "0.1.0"
    assert r.json()["model"]["status"] == "missing"

def test_session_accepts_query_token(settings):
    client = TestClient(create_app(settings))
    assert client.get(f"/api/session?token={settings.token}").status_code == 200

def test_options_preflight_is_unauthenticated(settings):
    client = TestClient(create_app(settings))
    assert client.options("/api/session", headers={"Origin": "http://localhost:5173"}).status_code == 200
```

`engine/tests/test_db.py`:

```python
def test_initialize_creates_tables(tmp_path):
    db = Database(tmp_path / "a.db")
    db.initialize()
    with db.connect() as conn:
        names = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    assert {"workspaces", "assets", "asset_files", "settings"} <= names
```

- [ ] **Step 3: 运行测试确认失败**

Run: `uv run --project engine pytest engine/tests/test_session.py engine/tests/test_db.py -v`
Expected: FAIL，`ModuleNotFoundError` 或 `assetfinder.config` 不存在。

- [ ] **Step 4: 实现配置、数据库、鉴权与 session 路由**

`pyproject.toml` 依赖：`fastapi`、`uvicorn[standard]`、`pydantic`、`pillow`、`watchdog`、`lancedb`、`pyarrow`、`xxhash`、`cn-clip`、`torch`、`torchvision`、`httpx`、`python-multipart`；dev 组：`pytest`、`pytest-asyncio`。为 torch/torchvision 配 `[[tool.uv.index]] url = "https://download.pytorch.org/whl/cpu"` 的 explicit index 与 `[tool.uv.sources]`。

`config.py` 的 `load_settings()` 创建所有目录（`mkdir(parents=True, exist_ok=True)`）后返回 `Settings`。
`db.py` 的 `initialize()` 建 `workspaces/assets/asset_files/settings` 四表（字段与设计文档 §6.1 完全一致），并建索引 `assets(workspace_id)`、`assets(kind)`、`assets(status)`。`connect()` 设置 `row_factory=sqlite3.Row`、`PRAGMA foreign_keys=ON`、`journal_mode=WAL`。
`app.py` 添加 CORS（`allow_origins=["*"]`、`allow_credentials=False`）与鉴权中间件：`OPTIONS` 放行，其余 `/api/` 路径校验 token，失败返回 `401 {"code":"unauthorized","message":"..."}`。
`__main__.py` 由环境变量读端口启动 `uvicorn.run(create_app(load_settings()), host="127.0.0.1", port=...)`。

- [ ] **Step 5: 依赖与平台冒烟验证**

Run: `uv sync --project engine`
Then: `uv run --project engine python -c "import torch, cn_clip.clip, lancedb, PIL, watchdog, sqlite3; print(torch.__version__)"`
Then: `uv run --project engine python -c "import lancedb, tempfile; lancedb.connect(tempfile.mkdtemp()); print('lancedb ok')"`
Expected: 两行均输出且退出码 0。若 `cn-clip`/torch 安装失败，停止并报告版本冲突，不要自行换模型方案。

- [ ] **Step 6: 运行测试确认通过**

Run: `uv run --project engine pytest engine/tests/test_session.py engine/tests/test_db.py -v`
Expected: 5 passed。

- [ ] **Step 7: 提交**

```bash
git add .gitignore docs engine
git commit -m "chore(engine): bootstrap FastAPI engine with config and sqlite"
```

---

### Task 2: Workspace 管理

**Files:**
- Create: `engine/assetfinder/core/workspaces.py`
- Create: `engine/assetfinder/api/workspaces.py`
- Modify: `engine/assetfinder/app.py`（注册 router）
- Test: `engine/tests/test_workspaces.py`

**Interfaces:**
- Produces: `Workspace(id: str, path: str, name: str, enabled: bool, exclude_globs: list[str], created_at: float, last_scan_at: float | None)`。
- Produces: `WorkspaceError(ValueError)`、`WorkspaceNotFound(KeyError)`。
- Produces: `add_workspace(db, raw_path: str, name: str | None = None) -> Workspace`、`list_workspaces(db) -> list[Workspace]`、`get_workspace(db, workspace_id: str) -> Workspace`、`update_workspace(db, workspace_id: str, *, enabled: bool | None = None, exclude_globs: list[str] | None = None) -> Workspace`、`delete_workspace(db, workspace_id: str) -> None`。
- Produces endpoints：`GET/POST /api/workspaces`、`PATCH/DELETE /api/workspaces/{id}`、`GET /api/workspaces/{id}/stats`（本任务返回 `{"asset_count": 0, "incomplete_count": 0}`，Task 6 改为真实统计）。
- 规则：路径必须存在且是目录；`path` 存 `resolve()` 后的绝对路径；同一路径重复、父子互相包含均抛 `WorkspaceError("目录与已有素材库重叠")`。

- [ ] **Step 1: 写失败测试**

```python
def test_add_and_list_workspace(db, tmp_path):
    ws = add_workspace(db, str(tmp_path))
    assert [w.id for w in list_workspaces(db)] == [ws.id]
    assert ws.enabled is True

def test_duplicate_path_rejected(db, tmp_path):
    add_workspace(db, str(tmp_path))
    with pytest.raises(WorkspaceError):
        add_workspace(db, str(tmp_path))

def test_nested_workspace_rejected(db, tmp_path):
    parent = tmp_path / "assets"; parent.mkdir()
    child = parent / "ui"; child.mkdir()
    add_workspace(db, str(parent))
    with pytest.raises(WorkspaceError):
        add_workspace(db, str(child))

def test_disable_keeps_row(db, tmp_path):
    ws = add_workspace(db, str(tmp_path))
    assert update_workspace(db, ws.id, enabled=False).enabled is False
    assert get_workspace(db, ws.id).enabled is False

def test_delete_cascades_assets(db, tmp_path):
    ws = add_workspace(db, str(tmp_path))
    with db.connect() as conn:
        conn.execute("insert into assets (id, workspace_id, kind, primary_path, related_paths, display_name, status, fingerprint, caption, indexed_at) values ('a', ?, 'image', 'x', '[]', 'x', 'ready', 'f', '', 0)", (ws.id,))
    delete_workspace(db, ws.id)
    with db.connect() as conn:
        assert conn.execute("select count(*) from assets").fetchone()[0] == 0
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_workspaces.py -v`
Expected: FAIL，函数未定义。

- [ ] **Step 3: 实现 core/workspaces.py 与 API**

`add_workspace` 用 `Path(raw).expanduser().resolve()`；用 `Path.is_relative_to` 判断与已存在路径的重叠（双向）。`id` 用 `uuid4().hex`。`exclude_globs` 以 JSON 数组存储。API 的 PATCH 只接受 `enabled`、`exclude_globs`；空 body 返回 400。DELETE 先删关联资产（SQLite 外键级联已保证），本任务不处理缩略图/向量（Task 12 补全）。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_workspaces.py -v`
Expected: 5 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder engine/tests
git commit -m "feat(engine): add workspace management api"
```

---

### Task 3: APNG 与 Spine 解析

**Files:**
- Create: `engine/assetfinder/indexing/__init__.py`
- Create: `engine/assetfinder/indexing/apng.py`
- Create: `engine/assetfinder/indexing/spine.py`
- Modify: `engine/tests/conftest.py`（追加图片/atlas 生成 helper）
- Test: `engine/tests/test_apng.py`
- Test: `engine/tests/test_spine.py`

**Interfaces:**
- Produces: `is_apng(path: Path) -> bool`（读 PNG chunk，`acTL` 出现在 `IDAT` 前即为真；非 PNG 返回 False）。
- Produces: `ApngMeta(frames: int, duration_ms: int, loops: int)`、`read_apng_meta(path: Path) -> ApngMeta`。
- Produces: `SpineMeta(version: str | None, animations: tuple[str, ...], skins: tuple[str, ...], slots: tuple[str, ...])`、`parse_spine_json(path: Path) -> SpineMeta`、`parse_skel_version(path: Path) -> str | None`。
- Produces: `AtlasPage(name: str, width: int, height: int)`、`AtlasRegion(name: str, page: str, x: int, y: int, width: int, height: int, rotate: bool)`、`AtlasData(pages: tuple[AtlasPage, ...], regions: tuple[AtlasRegion, ...])`、`parse_atlas(path: Path) -> AtlasData`、`crop_region(page_image: Image.Image, region: AtlasRegion) -> Image.Image`（返回 RGBA）。

- [ ] **Step 1: 写失败测试**

`test_apng.py`：

```python
def test_acTL_detected(tmp_path):
    p = tmp_path / "a.png"
    frames = [Image.new("RGBA", (8, 8), (i * 40, 0, 0, 255)) for i in range(3)]
    frames[0].save(p, save_all=True, append_images=frames[1:], duration=80, loop=0)
    assert is_apng(p) is True
    meta = read_apng_meta(p)
    assert meta.frames == 3
    assert meta.duration_ms == 240
    assert meta.loops == 0

def test_plain_png_is_not_apng(tmp_path):
    p = tmp_path / "a.png"; Image.new("RGB", (4, 4)).save(p)
    assert is_apng(p) is False
```

`test_spine.py`：

```python
def test_parse_spine_json(tmp_path):
    p = tmp_path / "hero.json"
    p.write_text(json.dumps({"skeleton": {"version": "4.1.24", "hash": "x"},
        "animations": {"idle": {}, "run": {}},
        "skins": [{"name": "default", "attachments": {}}],
        "slots": [{"name": "body", "bone": "root"}]}), encoding="utf-8")
    meta = parse_spine_json(p)
    assert meta.version == "4.1.24"
    assert meta.animations == ("idle", "run")
    assert meta.skins == ("default",)
    assert meta.slots == ("body",)

def test_parse_skel_version(tmp_path):
    p = tmp_path / "hero.skel"
    v = b"4.2.31"
    p.write_bytes(bytes([len(v)]) + v + b"\x00\x01")
    assert parse_skel_version(p) == "4.2.31"

def test_atlas_regions_and_rotate(tmp_path):
    atlas = tmp_path / "hero.atlas"
    atlas.write_text(
        "hero.png\nsize: 64,64\nformat: RGBA8888\nfilter: Linear,Linear\nrepeat: none\n"
        "body\n  rotate: true\n  xy: 2, 4\n  size: 20, 10\n  orig: 10, 20\n  offset: 0, 0\n"
        "head\n  rotate: false\n  xy: 30, 4\n  size: 8, 8\n  orig: 8, 8\n  offset: 0, 0\n",
        encoding="utf-8")
    data = parse_atlas(atlas)
    assert data.pages[0].name == "hero.png"
    body = next(r for r in data.regions if r.name == "body")
    assert (body.x, body.y, body.width, body.height, body.rotate) == (2, 4, 20, 10, True)
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    cropped = crop_region(img, body)
    assert cropped.size == (10, 20)
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_apng.py engine/tests/test_spine.py -v`
Expected: FAIL，模块不存在。

- [ ] **Step 3: 实现解析器**

APNG：读 8 字节签名后循环 `length(4)+type(4)+data+CRC(4)`；记录是否在首个 `IDAT` 前见过 `acTL`。元数据用 Pillow：`img.n_frames`；逐帧 `seek` 读 `info.get("duration", 0)`；`loops` 取首帧 `info.get("loop", 0)`。
Spine JSON：只依赖 `skeleton` 键判定合法；`animations/skins/slots` 兼容 dict 或 list 形态（skin 可以是 `[{"name":...}]` 或 `{"default": {...}}`），空值安全返回空元组。
Skel：读 1 字节长度，再读该长度的 UTF-8 字符串；越界/解码失败返回 `None`。
Atlas：按空行分组；组首行为 page 名；page 头解析 `size: W,H`；region 头为名称，属性行 `key: value`；解析 `rotate/xy/size/orig/offset`。`crop_region`：`rotate=false` 裁 `(x, y, x+w, y+h)`；`rotate=true` 在纹理中占 `(x, y, x+h, y+w)`，裁出后 `transpose(Image.Transpose.ROTATE_90)` 得到 `(w,h)`；`orig` 与 `offset` 本期不参与裁剪。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_apng.py engine/tests/test_spine.py -v`
Expected: 5 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder/indexing engine/tests
git commit -m "feat(engine): parse apng metadata and spine assets"
```

---

### Task 4: 扫描、资产聚合与指纹

**Files:**
- Create: `engine/assetfinder/indexing/scanner.py`
- Create: `engine/assetfinder/indexing/fingerprint.py`
- Test: `engine/tests/test_scanner.py`
- Test: `engine/tests/test_fingerprint.py`

**Interfaces:**
- Produces: `DiscoveredAsset(kind: Literal["image","apng","spine"], primary_path: Path, related_paths: tuple[Path, ...], display_name: str)`。
- Produces: `discover_workspace(root: Path, exclude_globs: Sequence[str]) -> list[DiscoveredAsset]`；结果按 `primary_path` 的 POSIX 字符串排序；不跟随符号链接（目录与文件均跳过）；跳过隐藏目录/文件与 `node_modules`、`.git`。
- Produces: `FileStat(path: str, size: int, mtime: float)`、`file_stats(asset: DiscoveredAsset) -> list[FileStat]`、`fingerprint_files(stats: Sequence[FileStat]) -> str`（对每个文件 `xxhash.xxh64` 内容，再按 `path\0size\0mtime\0hash` 排序拼接后 SHA256）。
- Produces: `asset_id(workspace_id: str, primary_path: Path) -> str`（`sha1(workspace_id + "\0" + resolved_path)`）。

- [ ] **Step 1: 写失败测试**

```python
def test_classifies_images_and_apng(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "a.png")
    Image.new("RGB", (4, 4)).save(tmp_path / "b.jpg")
    frames = [Image.new("RGBA", (4, 4)) for _ in range(2)]
    frames[0].save(tmp_path / "anim.png", save_all=True, append_images=frames[1:])
    got = {(a.kind, a.display_name) for a in discover_workspace(tmp_path, [])}
    assert ("image", "a") in got and ("image", "b") in got
    assert ("apng", "anim") in got

def test_spine_grouping_excludes_atlas_png_as_standalone(tmp_path):
    (tmp_path / "hero.atlas").write_text("hero.png\nsize: 32,32\nformat: RGBA8888\nfilter: Linear,Linear\nrepeat: none\nbody\n  rotate: false\n  xy: 0,0\n  size: 8,8\n  orig: 8,8\n  offset: 0,0\n", encoding="utf-8")
    Image.new("RGBA", (32, 32)).save(tmp_path / "hero.png")
    (tmp_path / "hero.json").write_text('{"skeleton":{"version":"4.1.0"},"animations":{},"skins":[],"slots":[]}', encoding="utf-8")
    assets = discover_workspace(tmp_path, [])
    assert [a.kind for a in assets] == ["spine"]
    spine = assets[0]
    assert spine.primary_path.name == "hero.json"
    assert {p.name for p in spine.related_paths} == {"hero.skel", "hero.atlas", "hero.png"} or {p.name for p in spine.related_paths} == {"hero.atlas", "hero.png"}

def test_json_preferred_over_skel(tmp_path):
    ...  # 建 hero.json + hero.skel + hero.atlas + hero.png，断言 primary_path 为 hero.json

def test_atlas_without_skeleton_is_not_spine(tmp_path):
    ...  # 只有 hero.atlas + hero.png，断言它们是普通 image

def test_exclude_glob_and_hidden_dir(tmp_path):
    Image.new("RGB", (4, 4)).save(tmp_path / "keep.png")
    (tmp_path / ".cache").mkdir(); Image.new("RGB", (4, 4)).save(tmp_path / ".cache" / "skip.png")
    Image.new("RGB", (4, 4)).save(tmp_path / "skip_me.png")
    got = {a.display_name for a in discover_workspace(tmp_path, ["skip_*.png"])}
    assert got == {"keep"}

def test_symlink_skipped(tmp_path):
    target = tmp_path / "real"; target.mkdir(); Image.new("RGB", (4, 4)).save(target / "a.png")
    link = tmp_path / "link"; link.symlink_to(target, target_is_directory=True)
    assert discover_workspace(tmp_path, []) == discover_workspace(target, [])
```

`test_fingerprint.py`：

```python
def test_fingerprint_changes_with_content_and_is_stable(tmp_path):
    p = tmp_path / "a.png"; p.write_bytes(b"one")
    first = fingerprint_files(file_stats(DiscoveredAsset("image", p, (), "a")))
    assert fingerprint_files(file_stats(DiscoveredAsset("image", p, (), "a"))) == first
    p.write_bytes(b"two")
    assert fingerprint_files(file_stats(DiscoveredAsset("image", p, (), "a"))) != first

def test_composite_includes_related_files(tmp_path):
    ...  # 改变 related 文件内容，指纹必须变化
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_scanner.py engine/tests/test_fingerprint.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现扫描器与指纹**

遍历用 `os.scandir` 或 `Path.iterdir`，进入目录前检查 `is_symlink()`。先收集所有 atlas：`*.atlas` 的 `stem` 作为基名；若同基名存在合法 `X.json`（`parse_spine_json` 不抛错且含 `skeleton`）或 `X.skel`，则形成 spine 资产：`primary_path` 优先 json，`related_paths` 为其余存在的骨架/atlas/atlas 页面 PNG（解析 `parse_atlas` 的 page 名并 resolve 到 atlas 同目录）。随后索引其余未归属的图片/APNG。`file_stats` 对 primary + related 全部文件 `stat`。`fingerprint_files` 对每个文件读 1MB 块累加 xxh64。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_scanner.py engine/tests/test_fingerprint.py -v`
Expected: 全部 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder/indexing engine/tests
git commit -m "feat(engine): discover and fingerprint library assets"
```

---

### Task 5: 缩略图与预览

**Files:**
- Create: `engine/assetfinder/indexing/thumbnails.py`
- Test: `engine/tests/test_thumbnails.py`

**Interfaces:**
- Produces: `THUMB_SIZE = 256`、`PreviewError(RuntimeError)`。
- Produces: `make_image_thumbnail(path: Path) -> Image.Image`（RGBA，等比 contain 到 256，透明底）。
- Produces: `make_apng_thumbnail(path: Path) -> Image.Image`（首/中/末帧各 256 格拼成 768×256，透明底）。
- Produces: `make_spine_thumbnail(atlas: AtlasData, base_dir: Path) -> Image.Image`（最大面积 region 裁出后 contain 到 256）。
- Produces: `make_spine_preview(atlas: AtlasData, base_dir: Path) -> Image.Image`（最多 12 个最大 region 排成 4 列网格，每格 256，画布至多 1024×1024）。
- Produces: `save_webp(image: Image.Image, out: Path) -> None`、`save_png(image: Image.Image, out: Path) -> None`。
- All functions raise `PreviewError` with a readable message on decode/IO failure; callers handle.

- [ ] **Step 1: 写失败测试**

```python
def test_image_thumbnail_contain(tmp_path):
    p = tmp_path / "wide.png"; Image.new("RGB", (512, 128), "red").save(p)
    thumb = make_image_thumbnail(p)
    assert thumb.mode == "RGBA"
    assert max(thumb.size) <= 256
    assert thumb.size[0] == 256 and thumb.size[1] == 64

def test_apng_thumbnail_has_three_panels(tmp_path):
    frames = [Image.new("RGBA", (8, 8), (i * 60, 0, 0, 255)) for i in range(3)]
    p = tmp_path / "a.png"; frames[0].save(p, save_all=True, append_images=frames[1:])
    thumb = make_apng_thumbnail(p)
    assert thumb.size == (768, 256)
    assert thumb.getpixel((10, 10))[0] == 0
    assert thumb.getpixel((768 - 10, 10))[0] == 120

def test_spine_thumbnail_picks_largest_region(tmp_path):
    ...  # atlas 两个 region，构造 32x32 红色 page；断言缩略图包含红色像素

def test_corrupt_image_raises_preview_error(tmp_path):
    p = tmp_path / "bad.png"; p.write_bytes(b"not an image")
    with pytest.raises(PreviewError):
        make_image_thumbnail(p)

def test_large_image_is_downscaled(tmp_path):
    p = tmp_path / "big.png"; Image.new("RGB", (3000, 2000), "blue").save(p)
    assert max(make_image_thumbnail(p).size) == 256
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_thumbnails.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现缩略图**

统一 helper：`_fit_contain(image, size)` 用 `Image.thumbnail` 后贴到透明画布居中。APNG 用 `ImageSequence.Iterator` 取 `[0, n//2, n-1]`。Spine 通过 `atlas.regions` 按 `width*height` 排序；页面图在 `base_dir / region.page`，用 Pillow 打开 `convert("RGBA")`；region 裁切调用 `crop_region`；无 region/页面缺失时抛 `PreviewError`。所有异常包装成 `PreviewError(str)`。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_thumbnails.py -v`
Expected: 5 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder/indexing/thumbnails.py engine/tests/test_thumbnails.py
git commit -m "feat(engine): render thumbnails and previews"
```

---

### Task 6: 资产入库、增量流水线、浏览与 SSE

**Files:**
- Create: `engine/assetfinder/core/assets_store.py`
- Create: `engine/assetfinder/core/events.py`
- Create: `engine/assetfinder/indexing/pipeline.py`
- Create: `engine/assetfinder/indexing/runner.py`
- Create: `engine/assetfinder/api/assets.py`
- Create: `engine/assetfinder/api/index.py`
- Create: `engine/assetfinder/api/events.py`
- Modify: `engine/assetfinder/app.py`（注册路由、lifespan 建 Database、EventBus）
- Modify: `engine/assetfinder/api/workspaces.py`（stats 用真实查询）
- Test: `engine/tests/test_pipeline.py`
- Test: `engine/tests/test_browse.py`
- Test: `engine/tests/test_events.py`

**Interfaces:**
- Produces: `AssetRecord(id, workspace_id, kind, primary_path, related_paths: tuple[str, ...], display_name, status, fingerprint, caption, thumbnail_key, preview_key, width, height, size_bytes, mtime, meta: dict, embedding_version: str | None, indexed_at: float, error: str | None)`。
- Produces: `AssetCard(id, workspace_id, kind, display_name, primary_path, status, thumbnail_key, width, height, meta, caption, score: float | None = None)`。
- Produces: `save_asset(db, record: AssetRecord, files: Sequence[FileStat]) -> None`、`delete_assets(db, ids: Sequence[str]) -> None`、`get_asset(db, asset_id) -> AssetRecord`、`list_asset_cards(db, *, kind: str, workspace_id: str | None, only_ready: bool, offset: int, limit: int) -> tuple[list[AssetCard], int]`、`asset_files_of(db, asset_id) -> list[FileStat]`、`assets_without_embeddings(db, limit: int) -> list[AssetRecord]`、`mark_embedded(db, asset_id: str, version: str) -> None`。
- Produces: `EventBus`：`bind_loop(loop)`、`publish(event_type: str, payload: dict) -> None`（线程安全）、`stream() -> AsyncIterator[dict]`。事件形如 `{"type": ..., "data": ...}`。
- Produces: `IndexPipeline(db, settings, publish: Callable[[str, dict], None], vectors=None, embedder=None)`；`scan_workspace(workspace_id: str) -> ScanSummary`、`status() -> IndexStatus`、`pause() -> None`、`resume() -> None`、`set_embedder(embedder) -> None`、`backfill_embeddings() -> int`。
- Produces: `ScanSummary(workspace_id, discovered, added, updated, deleted, failed)`、`IndexStatus(running: bool, paused: bool, workspace_id: str | None, done: int, total: int)`。
- Produces: `IndexRunner(pipeline)`：`request_scan(workspace_id) -> bool`、`status() -> IndexStatus`、`pause()`、`resume()`、`shutdown()`；同一时刻只跑一个扫描，期间的新请求记为 `pending`，当前扫描结束后再跑一次。
- Produces endpoints：`POST /api/workspaces/{id}/scan -> 202 {"started": bool}`、`GET /api/index/status`、`POST /api/index/pause`、`POST /api/index/resume`、`GET /api/assets/{id}`、`GET /api/assets/{id}/thumb`、`GET /api/assets/{id}/preview`、`GET /api/events`。
- 事件：`index_progress {running,paused,workspace_id,done,total,current}`、`index_finished {summary}`、`asset_changed {asset_id}`。`scan_workspace` 每处理一个资产 publish 一次进度；结束 publish `index_finished`。

- [ ] **Step 1: 写失败测试**

`test_pipeline.py`:

```python
def test_scan_indexes_mixed_assets(settings, db, sample_tree):
    events = []
    pipeline = IndexPipeline(db, settings, lambda t, d: events.append((t, d)))
    ws = add_workspace(db, str(sample_tree))
    summary = pipeline.scan_workspace(ws.id)
    assert summary.discovered == 4
    assert summary.added == 4 and summary.failed == 0
    with db.connect() as conn:
        rows = conn.execute("select kind, status from assets order by kind").fetchall()
    assert [(r["kind"], r["status"]) for r in rows] == [("apng", "ready"), ("image", "ready"), ("image", "ready"), ("spine", "ready")]
    assert any(t == "index_progress" for t, _ in events)

def test_rescan_does_not_reprocess_unchanged(settings, db, sample_tree):
    ...  # 第二次 scan，summary.added == 0 and summary.updated == 0

def test_modified_file_is_updated(settings, db, sample_tree):
    ...  # 改一张图的 mtime（os.utime），第二次 scan updated == 1

def test_deleted_file_removes_record_and_thumbnail(settings, db, sample_tree):
    ...  # 删源图，重扫；asset 行消失且 thumbnails 下对应 webp 不存在

def test_corrupt_image_recorded_as_error_without_aborting(settings, db, sample_tree):
    ...  # 放入 bad.png，scan 后 failed == 1，资产行 status == "error"，其余资产 ready

def test_preview_endpoint_rejects_path_outside_workspace(settings, db, sample_tree):
    ...  # insert asset with primary_path outside workspace; GET preview -> 403 or 404

def test_runner_does_not_block_and_coalesces_requests():
    release = threading.Event()
    class SlowPipeline:
        def scan_workspace(self, wid): release.wait(5); return ScanSummary(wid, 1, 1, 0, 0, 0)
        def status(self): return IndexStatus(True, False, None, 0, 0)
        def pause(self): pass
        def resume(self): pass
    runner = IndexRunner(SlowPipeline())
    assert runner.request_scan("w") is True
    assert runner.status().running is True
    assert runner.request_scan("w") is False   # 已在运行，记为 pending
    release.set()
    runner.shutdown()
```

`test_browse.py`:

```python
def test_browse_filters_and_pagination(settings, db, sample_tree):
    ...  # 3 image + 1 spine；kind=image -> total 3；limit=2 -> 2 items；offset=2 -> 1
```

`test_events.py`:

```python
def test_sse_event_format(settings):
    ...  # bus.publish("index_progress", {"done":1}) -> stream item == {"type":"index_progress","data":{"done":1}}
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_pipeline.py engine/tests/test_browse.py engine/tests/test_events.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现存储、事件、流水线与 runner**

`save_asset` 一个事务写 `assets`（upsert）并删除/重写该 id 的全部 `asset_files`。
`list_asset_cards` 只返回所属 workspace `enabled=1` 的行；`kind != "all"` 过滤 kind；`only_ready` 过滤 `status='ready'`；`total` 用同条件 count；排序 `indexed_at DESC, id`。
`EventBus` 为每个订阅者建 `asyncio.Queue(maxsize=1000)`，`publish` 在已 bind loop 时 `loop.call_soon_threadsafe(q.put_nowait, ...)`；未 bind 时只写日志。`stream` 逐条 `yield`，客户端断开时清理队列。
`IndexPipeline.scan_workspace`：`get_workspace` → `discover_workspace` → 对每个 discovered：对比库中 `AssetRecord` 与 `asset_files_of` 的 `(path,size,mtime)`；全部相同则跳过；否则解析、生成预览、算指纹、拼 caption、`save_asset`；删除库中存在但本次未发现的 id。每个资产包裹 `try/except`，失败写 `status="error"` 的 `AssetRecord`（有路径信息即可）并继续。`pause` 在资产之间检查 `threading.Event`。`assets_without_embeddings`/`mark_embedded` 供 Task 11。
caption 组装：`"静态图片/动态图/Spine 动画 " + display_name + " " + 相对目录 + " " + 动画名 + " " + 文件名`。
预览：图片/APNG 写 `thumbnails/{id}.webp`；Spine 写 thumb + `previews/{id}.png`。`preview_key` 仅 Spine 非空。
`IndexRunner` 用 `threading.Thread` 执行 `scan_workspace`，维护 `pending` set；`request_scan` 返回是否立即开始。`GET /api/index/status` 返回 pipeline 状态。
`GET /api/assets/{id}/preview`：spine 返回 previews 下的 PNG；image/apng 返回 `primary_path` 原文件，mime 分别为 `image/png|jpeg|webp|apng`。返回前 `Path.resolve()` 必须位于任一 workspace 根内，否则 403。
`GET /api/assets/{id}/thumb` 只允许 `thumbnails/{thumbnail_key}`，路径同样校验。
`/api/events` 用 `StreamingResponse`、`media_type="text/event-stream"`、`Cache-Control: no-cache`。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_pipeline.py engine/tests/test_browse.py engine/tests/test_events.py -v`
Expected: 全部 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder engine/tests
git commit -m "feat(engine): incremental indexing pipeline with browse api"
```

---

### Task 7: 模型清单与下载器

**Files:**
- Create: `engine/assetfinder/models/__init__.py`
- Create: `engine/assetfinder/models/manifest.py`
- Create: `engine/assetfinder/models/downloader.py`
- Create: `engine/assetfinder/models/model_manifest.json`
- Test: `engine/tests/test_downloader.py`

**Interfaces:**
- Produces: `ModelFile(name: str, size: int, sha256: str, urls: tuple[str, ...])`、`ModelManifest(id: str, name: str, version: str, files: tuple[ModelFile, ...])`、`load_manifest() -> ModelManifest`。
- Produces: `ModelDownloader(models_dir: Path, manifest: ModelManifest, on_progress: Callable[[dict], None])`；`download(pause_event: threading.Event) -> Path`；`DownloadPaused(RuntimeError)`、`IntegrityError(RuntimeError)`。
- Manifest 固定值：id `clip-cn-vit-b-16`，文件 `clip_cn_vit-b-16.pt`，size `753196934`，sha256 `5997ef32c50de18f3ac06eb5d746c324a639053c3bed8f2986f97ebb22b2ecde`，url 依次为 HF 与 hf-mirror 的 `resolve/main/clip_cn_vit-b-16.pt`。

- [ ] **Step 1: 写失败测试**

用本地 `ThreadingHTTPServer` 夹具提供 `/model.bin`，支持 Range，返回固定 1MB 内容与 sha。测试：

```python
def test_downloads_and_verifies(tmp_path, model_server, manifest):
    out = ModelDownloader(tmp_path, manifest, lambda p: None).download(threading.Event())
    assert out.read_bytes() == model_server.body
    assert not (tmp_path / "clip-cn-vit-b-16" / "clip_cn_vit-b-16.pt.part").exists()

def test_resumes_from_part(tmp_path, model_server, manifest):
    part = tmp_path / "clip-cn-vit-b-16" / "clip_cn_vit-b-16.pt.part"
    part.parent.mkdir(parents=True); part.write_bytes(model_server.body[:4096])
    ModelDownloader(tmp_path, manifest, lambda p: None).download(threading.Event())
    assert model_server.requests[-1].headers["Range"] == "bytes=4096-"

def test_sha_mismatch_keeps_part_and_raises(tmp_path, model_server, bad_manifest):
    with pytest.raises(IntegrityError):
        ModelDownloader(tmp_path, bad_manifest, lambda p: None).download(threading.Event())
    assert (tmp_path / "clip-cn-vit-b-16" / "clip_cn_vit-b-16.pt.part").exists()

def test_falls_back_to_second_mirror(tmp_path, model_server, manifest):
    ...  # 第一个 URL 404，第二个可用；断言成功

def test_pause_stops_download(tmp_path, slow_server, manifest):
    ...  # 下载开始后 set pause_event，断言 DownloadPaused 且 .part 存在
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_downloader.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现下载器**

`download` 目标目录 `models_dir / manifest.id`；已存在完整文件且 SHA 匹配直接返回。否则打开/续写 `.part`，按 `Range: bytes={size}-` 请求，`stream=True` 写块；每块后检查 `pause_event`，支持时更新进度 `{"downloaded": int, "total": int, "speed": float, "url": str}`。非 206 且已有 `.part` 时清空重下。所有 URL 失败抛最后一个错误。完成后 SHA256 校验，成功 `os.replace(part, final)`；失败保留 `.part` 并抛 `IntegrityError`。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_downloader.py -v`
Expected: 全部 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder/models engine/tests/test_downloader.py
git commit -m "feat(models): add resumable model downloader with sha256 verification"
```

---

### Task 8: 向量存储与 CLIP Embedder

**Files:**
- Create: `engine/assetfinder/core/lancedb_store.py`
- Create: `engine/assetfinder/search/__init__.py`
- Create: `engine/assetfinder/search/embedder.py`
- Test: `engine/tests/test_vector_store.py`
- Test: `engine/tests/test_embedder.py`

**Interfaces:**
- Produces: `VectorRow(asset_id: str, workspace_id: str, kind: str, status: str, vector: list[float])`、`VectorHit(asset_id: str, score: float)`。
- Produces: `VectorStore(uri: Path, dim: int = 512)`：`upsert(rows: Sequence[VectorRow]) -> None`、`delete(asset_ids: Sequence[str]) -> None`、`search(vector: Sequence[float], *, workspace_ids: Collection[str] | None, kinds: Collection[str] | None, only_ready: bool, limit: int) -> list[VectorHit]`、`get_vector(asset_id: str) -> list[float] | None`。distance=cosine，`score = 1 - _distance`。
- Produces: `Embedder` Protocol：`ready: bool`、`encode_text(text: str) -> list[float]`、`encode_image(image: Image.Image) -> list[float]`。
- Produces: `ClipEmbedder(model_path: Path, device: str = "cpu")`：`load() -> None`（线程安全，重复调用幂等）；`ready`；两个编码方法返回 L2 归一化的 512 维 `list[float]`；模型缺失抛 `ModelNotReady(RuntimeError)`。
- Produces: `EMBEDDING_VERSION = "clip-cn-vit-b-16:1"`。

- [ ] **Step 1: 写失败测试**

```python
def test_upsert_search_and_filters(tmp_path):
    store = VectorStore(tmp_path / "lance")
    store.upsert([
        VectorRow("a", "w1", "image", "ready", [1.0] + [0.0] * 511),
        VectorRow("b", "w1", "spine", "incomplete", [0.0, 1.0] + [0.0] * 510),
    ])
    hits = store.search([1.0] + [0.0] * 511, workspace_ids={"w1"}, kinds=None, only_ready=False, limit=10)
    assert hits[0].asset_id == "a" and hits[0].score > hits[1].score
    assert [h.asset_id for h in store.search([1.0] + [0.0] * 511, workspace_ids={"w1"}, kinds={"spine"}, only_ready=False, limit=10)] == ["b"]
    assert [h.asset_id for h in store.search([1.0] + [0.0] * 511, workspace_ids={"w1"}, kinds=None, only_ready=True, limit=10)] == ["a"]

def test_upsert_replaces_delete_and_get(tmp_path):
    ...  # 同 id upsert 覆盖；delete 后 search 为空；get_vector 取回

def test_empty_workspace_set_returns_no_hits(tmp_path):
    ...  # workspace_ids=set() -> []

def test_embedder_missing_model_raises(tmp_path):
    emb = ClipEmbedder(tmp_path / "nope.pt")
    with pytest.raises(ModelNotReady):
        emb.load()
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_vector_store.py engine/tests/test_embedder.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现 VectorStore 与 ClipEmbedder**

LanceDB：`lancedb.connect(str(uri))`；表不存在时用 `pa.schema([("asset_id", pa.string()), ..., ("vector", pa.list_(pa.float32(), dim))])` 建空表。`upsert` 先 `delete(f'asset_id IN ({quoted})')` 再 `add(rows)`；`where` 由目标集合拼 `asset_id IN (...)` / `workspace_id IN (...)` / `kind IN (...)` / `status = 'ready'`，字符串用单引号并转义。`get_vector` 用 `table.search().where(...)` 或 `to_arrow()` 过滤后取首行；实现方式由 LarkDB 版本决定，但接口不变。
`ClipEmbedder`：`torch.set_num_threads(max(1, os.cpu_count()//2))`；`load` 用 `cn_clip.clip.load_checkpoint(str(model_path), device=device)` 得到 `(model, preprocess)`，`model.eval()`；`encode_image` 用 `preprocess(image.convert("RGB"))`；`encode_text` 用 `cn_clip.clip.tokenize([text])`；结果 `F.normalize(..., dim=-1).cpu().numpy()[0].tolist()`。模型路径不存在或加载异常统一抛 `ModelNotReady`。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_vector_store.py engine/tests/test_embedder.py -v`
Expected: 全部 passed；需要真实模型的测试标 `@pytest.mark.skipif(not os.getenv("ASSETFINDER_TEST_MODEL"), ...)`。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder/core engine/assetfinder/search engine/tests
git commit -m "feat(search): add lancedb vector store and clip embedder"
```

---

### Task 9: 检索服务（文本、关键词、过滤、分页）

**Files:**
- Create: `engine/assetfinder/search/service.py`
- Create: `engine/assetfinder/search/vector_math.py`
- Create: `engine/assetfinder/api/search.py`
- Modify: `engine/assetfinder/app.py`（注册 router）
- Test: `engine/tests/test_search.py`

**Interfaces:**
- Produces: `SearchFilters(kind: str = "all", workspace_id: str | None = None, only_ready: bool = False)`。
- Produces: `SearchRequest(query: str | None, image_vector: list[float] | None, text_weight: float, filters: SearchFilters, limit: int = 100, offset: int = 0)`。
- Produces: `SearchPage(items: list[AssetCard], total: int, offset: int, limit: int, semantic: bool)`。
- Produces: `combine_vectors(image_vector: Sequence[float], text_vector: Sequence[float], text_weight: float) -> list[float]`（权重归一化后逐维相加，再 L2 归一化；`text_weight` clamp 到 0..1）。
- Produces: `search_assets(db, vectors: VectorStore | None, embedder: Embedder | None, request: SearchRequest) -> SearchPage`。
- Produces endpoint: `POST /api/search`，body `{query?, image_query_id?, weights?, filters?, limit?, offset?}`。本任务尚不解析 `image_query_id`（Task 10 接上），收到时返回 400 `image_query_not_supported`。
- 规则：无 query 且无 image → SQLite 浏览；有 query 无 image → 文本向量 + LIKE 混合；有 image 无 query → 图像向量；两者都有 → `combine_vectors(image, text, 0.35)`（weights=`"balanced"` 时 0.5）。
- 语义候选上限 200；关键词精确命中最多补 30 条，分数 0.3；关键词命中给语义候选 `score = min(1, score + 0.1)`。结果 dedupe 后按分数降序、`indexed_at` 降序，再切片 `offset:offset+limit`；`total` 为合并后总数。
- 禁用 workspace 的资产永远不出现。

- [ ] **Step 1: 写失败测试**

```python
def test_text_search_returns_semantic_order(settings, db, sample_tree, fake_embedder, vector_store):
    ...  # 3 资产分别嵌入基向量；查询与第 2 个最相似；断言第一名为该资产，semantic=True

def test_two_char_chinese_keyword_hits(db, sample_tree, fake_embedder, vector_store):
    ...  # 文件名 "木箱.png"，查询 "木箱"；断言它在结果中且 score > 0.3

def test_browse_without_query_uses_sqlite_pagination(settings, db, sample_tree):
    page = search_assets(db, None, None, SearchRequest(None, None, 0.0, SearchFilters(), limit=2, offset=0))
    assert isinstance(page, SearchPage) and len(page.items) <= 2 and page.total >= 4 and page.semantic is False

def test_filters_exclude_disabled_workspace(settings, db, sample_tree):
    ...  # 禁用 sample_tree 后查询返回 total 0

def test_combine_vectors_weights_and_norm():
    v = combine_vectors([1.0, 0.0], [0.0, 1.0], text_weight=0.5)
    assert v == pytest.approx([0.70710678, 0.70710678], abs=1e-6)
    assert combine_vectors([3.0, 4.0], [0.0, 1.0], text_weight=0.0) == pytest.approx([0.6, 0.8])

def test_semantic_unavailable_without_embedder(settings, db, sample_tree):
    page = search_assets(db, None, None, SearchRequest("火焰", None, 0.0, SearchFilters(), 10, 0))
    assert page.semantic is False and page.items == []
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_search.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现检索**

先取启用 workspace id 集合；指定 `workspace_id` 时若该 workspace 禁用直接返回空。无文本语义时用 `list_asset_cards` 分页返回。语义路径：`embedder.encode_text` → `vectors.search(limit=max(200, offset+limit))` → 取 SQLite 卡片（保持分数）→ 关键词补充：`LIKE '%' || q || '%'` 对 `display_name/caption/primary_path`，最多 30 条，未出现的资产卡片加入。Kind/only_ready 在 SQLite 侧和向量过滤都生效。API 序列化卡片并附加 `thumb_url = f"/api/assets/{id}/thumb"`。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_search.py -v`
Expected: 全部 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder engine/tests/test_search.py
git commit -m "feat(search): hybrid text search with filters and pagination"
```

---

### Task 10: 以图搜图与相似资产

**Files:**
- Create: `engine/assetfinder/search/image_query.py`
- Modify: `engine/assetfinder/api/search.py`
- Modify: `engine/assetfinder/api/assets.py`（similar 端点）
- Test: `engine/tests/test_image_query.py`

**Interfaces:**
- Produces: `ImageQueryCache(tmp_dir: Path, ttl_seconds: int = 3600, max_bytes: int = 20 * 1024 * 1024)`：`put(image: Image.Image) -> str`（返回 uuid hex）、`get(query_id: str) -> Image.Image | None`、`cleanup() -> int`。
- Produces endpoint：`POST /api/search/image`（multipart 字段 `file`）→ `{"image_query_id": str, "thumb_url": str}`；超过 20MB 返回 413；非图片 400；模型未就绪 409。
- Produces endpoint：`GET /api/assets/{id}/similar?limit=&offset=` → `SearchPage`；使用该资产在 VectorStore 中的向量；资产无向量返回 409。
- Modify: `POST /api/search` 接受 `image_query_id`，从缓存取图并编码；`weights` 为 `"image"`（默认，text_weight=0.35）或 `"balanced"`（0.5）。
- 上传图片缩略图写 `tmp/{query_id}.webp`，`thumb_url = /api/search/image/{query_id}/thumb`；加该 GET 端点，返回 WebP。

- [ ] **Step 1: 写失败测试**

```python
def test_upload_and_search_by_image(settings, db, sample_tree, fake_embedder, vector_store, client):
    ...  # 上传一张与资产 A 相同的纯色图；POST /api/search {image_query_id}；断言首名为 A

def test_reject_oversize_and_non_image(settings, client):
    ...  # 413 与 400

def test_image_query_ttl_cleanup(tmp_path):
    cache = ImageQueryCache(tmp_path, ttl_seconds=0, max_bytes=1024)
    qid = cache.put(Image.new("RGB", (4, 4)))
    assert cache.get(qid) is not None
    cache.cleanup()
    assert cache.get(qid) is None

def test_similar_asset_returns_page(settings, db, sample_tree, fake_embedder, vector_store, client):
    ...  # GET /api/assets/{id}/similar -> 200，首名为自身

def test_similar_without_vector_returns_409(settings, db, client):
    ...  # 资产无向量 -> 409
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_image_query.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现上传缓存与端点**

`ImageQueryCache` 内存字典 `{id: (Image, expires_at, thumb_path)}`；`put` 保存原图尺寸的 RGB 副本与 64px WebP；`get` 过期视为不存在；`cleanup` 删过期文件与内存项。应用启动时清理 `tmp/` 下过期文件（`lifespan`）。
上传端点用 `UploadFile` 读入内存（限制 20MB），`PIL.Image.open` 验证，失败 400。
`similar`：`vectors.get_vector(id)`；调用 `search_assets`，`request.image_vector=vector` 且 query=None。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_image_query.py -v`
Expected: 全部 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder engine/tests/test_image_query.py
git commit -m "feat(search): image-to-image search and similar assets"
```

---

### Task 11: 模型管理、补向量与降级

**Files:**
- Create: `engine/assetfinder/models/manager.py`
- Create: `engine/assetfinder/api/models.py`
- Modify: `engine/assetfinder/app.py`（创建并注入 ModelManager）
- Modify: `engine/assetfinder/api/session.py`（返回真实模型状态）
- Modify: `engine/assetfinder/indexing/pipeline.py`（新资产写向量）
- Test: `engine/tests/test_model_manager.py`

**Interfaces:**
- Produces: `ModelStatus(state: Literal["missing","downloading","paused","verifying","loading","ready","error"], downloaded: int, total: int, speed: float, error: str | None)`。
- Produces: `ModelManager(settings, manifest, embedder_factory, events: Callable[[str, dict], None])`：`status() -> ModelStatus`、`start_download() -> None`、`pause() -> None`、`retry() -> None`、`embedder() -> Embedder | None`；`attach_pipeline(pipeline: IndexPipeline) -> None`。
- Produces endpoints：`GET /api/models`、`POST /api/models/{id}/download`（202）、`POST /api/models/{id}/pause`、`POST /api/models/{id}/retry`。
- 状态持久化：`settings` 表键 `model.clip-cn-vit-b-16`，值 JSON `{state, downloaded, error}`；启动时按文件 SHA 与 settings 恢复为 `ready` 或 `missing`。
- `embedder_factory: Callable[[Path], Embedder]` 默认 `lambda p: ClipEmbedder(p)`，测试注入 fake。
- 下载线程：`downloading` → `verifying` → `loading` → `ready`；调用 `pipeline.set_embedder(embedder)` 后启动后台线程执行 `pipeline.backfill_embeddings()`；每一步 publish `model_state` / `model_progress`。
- `IndexPipeline`：有 embedder 时新资产写向量（`vectors.upsert`）并 `mark_embedded`；无则 `embedding_version=None`；`backfill_embeddings` 遍历 `assets_without_embeddings`，用资产缩略图编码 → upsert → mark。缩略图不存在时跳过并保持 NULL。

- [ ] **Step 1: 写失败测试**

```python
def test_download_state_machine(settings, tmp_path, fake_factory):
    ...  # start_download -> 最终 ready；事件包含 model_state ready；embedder 可用

def test_pause_and_retry(settings, tmp_path, fake_downloader):
    ...  # download 阻塞 -> pause -> paused；retry -> ready

def test_sha_mismatch_sets_error_and_keeps_semantic_off(settings, tmp_path):
    ...  # fake downloader 抛 IntegrityError -> state error；session.model.status == "error"

def test_ready_triggers_backfill(settings, db, sample_tree, fake_embedder, vector_store):
    ...  # 先无模型 scan，资产 embedding_version 为 NULL；become ready；backfill 后全部非空，向量可检索

def test_new_assets_get_vectors_when_model_ready(settings, db, sample_tree, fake_embedder, vector_store):
    ...  # pipeline.set_embedder 后 scan；vector_store.search 能命中
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_model_manager.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现 ModelManager 与 API**

`ModelManager` 内部锁保护状态；`start_download` 在 `missing/error/paused/ready(文件缺失)` 时允许；线程 daemon。`_download_worker` 调 `ModelDownloader.download(self._pause_event)`，捕获 `DownloadPaused → paused`、`IntegrityError/OSError → error`；成功后 `verifying`（下载器已校验）→ `loading`（`embedder.load()`）→ `ready`。`embedder` 暴露已加载实例。`attach_pipeline` 后 ready/backfill。
`session` 返回 `model.status()` 摘要与 `semantic_ready`。
API 的 `{id}` 不匹配 manifest id 返回 404。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_model_manager.py -v`
Expected: 全部 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder engine/tests/test_model_manager.py
git commit -m "feat(models): manage download lifecycle and embedding backfill"
```

---

### Task 12: 实时监听、启动增量与删除清理

**Files:**
- Create: `engine/assetfinder/indexing/watcher.py`
- Modify: `engine/assetfinder/app.py`（lifespan 启动扫描与 watcher）
- Modify: `engine/assetfinder/api/workspaces.py`（DELETE 清理缓存与向量）
- Create: `engine/assetfinder/api/settings.py`
- Modify: `engine/assetfinder/core/workspaces.py`（如需级联辅助查询）
- Modify: `engine/assetfinder/app.py`（注册 settings router、lifespan 注入 watcher/runner）
- Test: `engine/tests/test_watcher.py`
- Test: `engine/tests/test_cleanup.py`

**Interfaces:**
- Produces: `WorkspaceWatcher(runner: IndexRunner, debounce_ms: int = 500)`：`start(workspaces: Sequence[Workspace]) -> None`、`update(workspaces: Sequence[Workspace]) -> None`、`stop() -> None`、`enqueue(path: Path) -> None`（测试可直接调用以绕过 watchdog 延迟）。
- Produces: `delete_workspace_data(db, workspace_id: str, settings: Settings, vectors: VectorStore | None) -> None`：删除 SQLite 资产、LanceDB 向量、缩略图/预览文件；不触碰源文件。
- 设置项：`settings` 表中 `watch_enabled` 默认 `"true"`、`auto_scan_on_start` 默认 `"true"`。`GET/PATCH /api/settings` 暴露这两项（本任务新增端点）。
- 启动行为（lifespan）：初始化后若 `auto_scan_on_start`，对每个 enabled workspace 调 `runner.request_scan(id)`；若 `watch_enabled`，启动 watcher。

- [ ] **Step 1: 写失败测试**

```python
def test_burst_events_coalesce_into_one_rescan(fake_runner, tmp_path):
    watcher = WorkspaceWatcher(fake_runner, debounce_ms=50)
    watcher.start([Workspace("w", str(tmp_path), "w", True, [], 0, None)])
    for _ in range(20):
        watcher.enqueue(tmp_path / "a.png")
    watcher._flush_now()  # 测试辅助：立即处理待处理集合
    assert fake_runner.calls.count("w") == 1

def test_disabled_workspace_not_watched(fake_runner, tmp_path):
    ...  # enabled=False -> enqueue 后无调用

def test_delete_workspace_data_removes_cache_not_source(settings, db, sample_tree, vector_store):
    ...  # scan 后删除 workspace：assets=0，vectors search 空，缩略图文件不存在，源 PNG 仍存在

def test_startup_scans_enabled_workspaces(settings, db, sample_tree):
    ...  # 构造 app lifespan 后 fake runner 收到 enabled workspace
```

- [ ] **Step 2: 运行确认失败**

Run: `uv run --project engine pytest engine/tests/test_watcher.py engine/tests/test_cleanup.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现 watcher 与清理**

watchdog `FileSystemEventHandler`：记录受影响文件的 workspace；用 `threading.Timer(debounce_ms/1000, _flush)` 合并；`_flush` 对每个 workspace 调 `runner.request_scan`；处理中关闭 timer，新事件重置 timer。`stop` 取消 timer 与 observer。`update` 重建 observer 监视列表。watchdog 的异常只记日志，不影响引擎。
删除清理：先取该 workspace 下所有资产 id 与 thumbnail/preview key；`vectors.delete(ids)`；删文件（不存在忽略）；DB 删除 workspace（级联）。所有文件路径必须在 `settings` 缓存目录内，防止越界。
`GET/PATCH /api/settings` 读写 `watch_enabled`、`auto_scan_on_start`；PATCH 后调用 watcher.update/stop 或 runner。

- [ ] **Step 4: 运行测试**

Run: `uv run --project engine pytest engine/tests/test_watcher.py engine/tests/test_cleanup.py -v`
Expected: 全部 passed。

- [ ] **Step 5: 提交**

```bash
git add engine/assetfinder engine/tests
git commit -m "feat(engine): watch workspaces and clean derived data"
```

---

### Task 13: Electron 壳、preload 与前端 API 客户端

**Files:**
- Create: `package.json`（根，脚本转发）
- Create: `desktop/package.json`
- Create: `desktop/electron.vite.config.ts`
- Create: `desktop/tsconfig.json`
- Create: `desktop/tsconfig.node.json`
- Create: `desktop/tsconfig.web.json`
- Create: `desktop/vitest.config.ts`
- Create: `desktop/src/main/index.ts`
- Create: `desktop/src/main/engine.ts`
- Create: `desktop/src/main/engineCommand.ts`
- Create: `desktop/src/main/ipc.ts`
- Create: `desktop/src/preload/index.ts`
- Create: `desktop/src/preload/index.d.ts`
- Create: `desktop/src/renderer/index.html`
- Create: `desktop/src/renderer/src/main.tsx`
- Create: `desktop/src/renderer/src/app/App.tsx`
- Create: `desktop/src/shared/api.ts`
- Create: `desktop/src/shared/types.ts`
- Test: `desktop/src/shared/api.test.ts`
- Test: `desktop/src/main/engineCommand.test.ts`

**Interfaces:**
- Produces: root scripts：`dev` → `pnpm --dir desktop dev`、`typecheck`、`test`、`build`。
- Produces: `engineCommand(engineDir: string): { command: string; args: string[] }`，开发期返回 `uv` + `["run","--project",engineDir,"python","-m","assetfinder"]`。
- Produces: `buildApiUrl(baseUrl: string, path: string, token: string, params?: Record<string,string|number|undefined>): string`（`path` 以 `/` 开头；token 放查询参数；跳过 undefined）。
- Produces: `buildSseUrl(baseUrl: string, token: string): string` → `${baseUrl}/api/events?token=${token}`。
- Produces: `window.assetfinder`：`{ engine: { baseUrl, token }, platform, pickFolder(): Promise<string|null>, pickImage(): Promise<{name, data: ArrayBuffer}|null>, revealPath(path): Promise<void> }`。
- Produces types in `shared/types.ts`：`Workspace`、`AssetCard`、`AssetDetail`、`SearchPage`、`SearchFilters`、`ModelStatus`、`IndexStatus`、`SessionInfo`，字段与引擎 JSON 一致（`thumb_url`、`preview_url`、`image_query_id`）。
- Main 流程：`get-port` 取空闲端口 → 生成 `crypto.randomBytes(32).toString("hex")` token → spawn 引擎，env 含 `ASSETFINDER_DATA_DIR=app.getPath("userData")`、`ASSETFINDER_PORT`、`ASSETFINDER_TOKEN`、`PYTHONUNBUFFERED=1` → 轮询 `/api/session` 最多 20s → 创建窗口。失败弹 `dialog.showErrorBox` 并退出。

- [ ] **Step 1: 初始化前端工程与依赖**

创建 `desktop/package.json`（`type: "module"`，scripts：`dev/typecheck/test/build`）、三份 tsconfig、`electron.vite.config.ts`、`vitest.config.ts`（`environment: "jsdom"`）、renderer 的 `index.html` 与最小 `main.tsx`。
依赖：`electron`、`electron-vite`、`vite`、`react`、`react-dom`、`antd`、`@ant-design/icons`、`@tanstack/react-query`、`zustand`、`@tanstack/react-virtual`、`get-port`；dev：`typescript`、`vitest`、`jsdom`、`@testing-library/react`、`@types/react`、`@types/react-dom`、`@types/node`、`electron-builder`。
Run: `pnpm --dir desktop install`

- [ ] **Step 2: 写失败测试**

`desktop/src/shared/api.test.ts`:

```ts
import { describe, expect, it } from "vitest";
import { buildApiUrl, buildSseUrl } from "./api";

it("builds thumb url with token and skips undefined", () => {
  expect(buildApiUrl("http://127.0.0.1:9000", "/api/assets/a/thumb", "t")).toBe(
    "http://127.0.0.1:9000/api/assets/a/thumb?token=t",
  );
  expect(buildApiUrl("http://x", "/api/search", "t", { limit: 10, offset: undefined })).toBe(
    "http://x/api/search?token=t&limit=10",
  );
});

it("builds sse url", () => {
  expect(buildSseUrl("http://x", "t")).toBe("http://x/api/events?token=t");
});
```

`desktop/src/main/engineCommand.test.ts`:

```ts
import { expect, it } from "vitest";
import { engineCommand } from "./engineCommand";

it("builds dev engine command", () => {
  expect(engineCommand("C:/repo/engine")).toEqual({
    command: "uv",
    args: ["run", "--project", "C:/repo/engine", "python", "-m", "assetfinder"],
  });
});
```

- [ ] **Step 3: 运行确认失败**

Run: `pnpm --dir desktop test`
Expected: FAIL，`shared/api` 与 `engineCommand` 不存在。

- [ ] **Step 4: 实现 main/preload 与最小渲染层**

`engineCommand.ts` 为纯函数，供测试与 `engine.ts` 使用。
`ipc.ts` 注册 `dialog:pickFolder`、`dialog:pickImage`（读文件返回 ArrayBuffer）、`shell:reveal`。
`engine.ts` 负责 `get-port`、生成 token、spawn、20s 健康轮询、进程退出回调、`app.on("before-quit")` 回收。引擎 stdout/stderr 转发到 main 日志。
`main/index.ts`：单实例锁、窗口 1440×900、最小 1100×720、`contextIsolation: true`、`nodeIntegration: false`、`sandbox: true`；开发加载 `ELECTRON_RENDERER_URL`，生产 `loadFile`。
preload 用 `contextBridge.exposeInMainWorld` 暴露接口；引擎信息由 main 通过 `ipcRenderer.sendSync("engine:info")` 注入。
`App.tsx` 首版：标题、`GET /api/session` 状态（已连接/版本/模型状态），失败显示错误文本。用 `useQuery` 轮询一次即可。

- [ ] **Step 5: 运行前端测试与类型检查**

Run: `pnpm --dir desktop test && pnpm --dir desktop typecheck`
Expected: vitest 3 passed；tsc 无错误。

- [ ] **Step 6: 启动冒烟**

Run: `pnpm --dir desktop dev`
Expected: 窗口打开，显示“引擎已连接 · 版本 0.1.0 · 模型 missing”。若引擎启动失败，UI 显示错误而不是白屏。

- [ ] **Step 7: 提交**

```bash
git add package.json desktop
git commit -m "feat(desktop): bootstrap electron shell with python sidecar"
```

---

### Task 14: 素材库、状态栏与设置界面

**Files:**
- Create: `desktop/src/renderer/src/app/Layout.tsx`
- Create: `desktop/src/renderer/src/app/theme.ts`
- Create: `desktop/src/renderer/src/shared/apiClient.ts`
- Create: `desktop/src/renderer/src/shared/useEventStream.ts`
- Create: `desktop/src/renderer/src/shared/useIndexStatus.ts`
- Create: `desktop/src/renderer/src/features/workspaces/WorkspacePanel.tsx`
- Create: `desktop/src/renderer/src/features/workspaces/WorkspaceSettings.tsx`
- Create: `desktop/src/renderer/src/features/status/StatusBar.tsx`
- Create: `desktop/src/renderer/src/features/settings/SettingsDrawer.tsx`
- Modify: `desktop/src/renderer/src/app/App.tsx`
- Test: `desktop/src/renderer/src/shared/status.test.ts`

**Interfaces:**
- Produces: `apiClient` 基于 `fetch`，自动带 `X-AssetFinder-Token`；`workspaces.list/add/update/remove/stats`、`settings.get/patch`、`index.status/pause/resume/scan`。
- Produces: `useEventStream(onEvent)`：`EventSource(buildSseUrl(...))`；`onerror` 后 3s 重连；卸载时关闭；解析 `event.data` JSON 调 `onEvent`。
- Produces: `mergeIndexStatus(prev: IndexStatus, event: {type: string; data: any}): IndexStatus`（纯函数，测试点）。
- UI：左侧目录列表（启用开关、资产数、状态点、添加目录、删除确认）；底部状态栏（`done/total`、暂停/继续、总数、错误数）；设置抽屉（排除规则多行文本、实时监听开关、启动增量开关、数据目录只读展示）。
- SSE 事件驱动 `queryClient.invalidateQueries`：`index_finished`、`asset_changed`、`workspace_stats` 后刷新目录/统计；`index_progress` 只更新状态栏本地状态。

- [ ] **Step 1: 写失败测试**

```ts
it("merges progress into status", () => {
  const prev = { running: true, paused: false, workspace_id: "w", done: 1, total: 9 };
  expect(mergeIndexStatus(prev, { type: "index_progress", data: { done: 4 } })).toEqual({ ...prev, done: 4 });
});

it("ignores unrelated events", () => {
  const prev = { running: false, paused: false, workspace_id: null, done: 0, total: 0 };
  expect(mergeIndexStatus(prev, { type: "model_progress", data: { done: 1 } })).toEqual(prev);
});
```

- [ ] **Step 2: 运行确认失败**

Run: `pnpm --dir desktop test`
Expected: FAIL。

- [ ] **Step 3: 实现布局、目录管理、状态栏与设置**

用 Ant Design `Layout/Sider/Menu/Tooltip/Badge/Progress/Modal/Drawer/Switch/Input.TextArea`。添加目录调用 `window.assetfinder.pickFolder()` → `workspaces.add`；添加失败（重叠/重复）用 `message.error` 显示后端 message。删除用 `Modal.confirm`，文案明确“只删除索引，不删除源文件”。暂停/继续调用 API 并刷新状态。设置 PATCH 乐观更新，失败回滚。

- [ ] **Step 4: 运行测试与类型检查**

Run: `pnpm --dir desktop test && pnpm --dir desktop typecheck`
Expected: 全部通过。

- [ ] **Step 5: 手动验证**

准备一个临时目录（Task 17 的 `scripts/make_samples.py` 可先生成）：添加、禁用、删除目录；观察状态栏从 0/4 走到 4/4；暂停后进度停止，继续后完成。

- [ ] **Step 6: 提交**

```bash
git add desktop/src
git commit -m "feat(desktop): workspace management and indexing status"
```

---

### Task 15: 搜索、结果网格与详情

**Files:**
- Create: `desktop/src/renderer/src/features/search/SearchBar.tsx`
- Create: `desktop/src/renderer/src/features/search/FilterBar.tsx`
- Create: `desktop/src/renderer/src/features/search/ImageQueryChip.tsx`
- Create: `desktop/src/renderer/src/features/search/ResultGrid.tsx`
- Create: `desktop/src/renderer/src/features/search/AssetCardView.tsx`
- Create: `desktop/src/renderer/src/features/search/useSearch.ts`
- Create: `desktop/src/renderer/src/features/detail/AssetDetailDrawer.tsx`
- Create: `desktop/src/renderer/src/shared/useDebouncedValue.ts`
- Create: `desktop/src/renderer/src/shared/searchParams.ts`
- Modify: `desktop/src/renderer/src/app/App.tsx`
- Test: `desktop/src/renderer/src/shared/useDebouncedValue.test.ts`
- Test: `desktop/src/renderer/src/shared/searchParams.test.ts`

**Interfaces:**
- Produces: `useDebouncedValue<T>(value: T, delayMs: number): T`。
- Produces: `buildSearchBody(state: SearchState): SearchBody`。`SearchState = { query: string; imageQueryId: string | null; weights: "image" | "balanced"; kind: "all"|"image"|"apng"|"spine"; workspaceId: string | null; onlyReady: boolean }`。`SearchBody = { query?: string; image_query_id?: string; weights?: "image"|"balanced"; filters: { kind: string; workspace_id?: string; only_ready: boolean }; limit: number; offset: number }`；空 query 与空 image 字段省略；`workspaceId` 为 null 时省略 `workspace_id`。
- Produces: `useSearch(state, enabled)`：TanStack `useInfiniteQuery`，`queryKey: ["search", state]`，`pageParam` 为 offset，每页 100；返回 `items`、`total`、`semantic`、`fetchNextPage`、`hasNextPage`。
- Produces: `ResultGrid`：`useVirtualizer` 行虚拟化，卡片 4 列（宽 < 1280 时 3 列）；滚动接近底部自动 `fetchNextPage`。
- Produces: `AssetDetailDrawer(assetId, onClose)`；详情字段来自 `GET /api/assets/{id}`，包含 `related_paths`、`meta.animations|skins|slots|version|frames`。
- 图片查询：`POST /api/search/image` 上传 `FormData`；返回的 `image_query_id` 与 `thumb_url` 保存在搜索状态；窗口级 `dragover/drop` 与 `paste` 事件都走同一上传函数。
- “搜相似”调用 `GET /api/assets/{id}/similar`，结果替换网格；用 `similar: {id, name}` 状态表示，清空搜索或点 chip 的关闭时退出相似模式。

- [ ] **Step 1: 写失败测试**

`useDebouncedValue.test.ts`:

```ts
import { renderHook } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { useDebouncedValue } from "./useDebouncedValue";

afterEach(() => vi.useRealTimers());

it("debounces value changes", () => {
  vi.useFakeTimers();
  const { result, rerender } = renderHook(({ v }) => useDebouncedValue(v, 250), {
    initialProps: { v: "a" },
  });
  rerender({ v: "ab" });
  expect(result.current).toBe("a");
  vi.advanceTimersByTime(249);
  expect(result.current).toBe("a");
  vi.advanceTimersByTime(1);
  expect(result.current).toBe("ab");
});
```

`searchParams.test.ts`:

```ts
it("omits empty query and null workspace", () => {
  expect(buildSearchBody({ query: "", imageQueryId: null, weights: "image", kind: "all", workspaceId: null, onlyReady: false }))
    .toEqual({ filters: { kind: "all", only_ready: false }, limit: 100, offset: 0 });
});

it("includes text, image and weights", () => {
  expect(buildSearchBody({ query: "火焰", imageQueryId: "q1", weights: "balanced", kind: "apng", workspaceId: "w1", onlyReady: true }))
    .toEqual({ query: "火焰", image_query_id: "q1", weights: "balanced", filters: { kind: "apng", workspace_id: "w1", only_ready: true }, limit: 100, offset: 0 });
});
```

- [ ] **Step 2: 运行确认失败**

Run: `pnpm --dir desktop test`
Expected: FAIL，`useDebouncedValue` 与 `buildSearchBody` 不存在。

- [ ] **Step 3: 实现搜索交互**

`SearchBar`：受控输入 + 250ms 防抖值触发查询；Enter 立即把当前输入写入已提交状态；显示搜索中/结果数。`FilterBar` 用 `Segmented`（全部/图片/APNG/Spine）、目录 `Select`、`Switch`（仅可用）。图片按钮调用 `pickImage`；拖放与粘贴通过 `File` 对象上传。`ImageQueryChip` 显示 64px 缩略图与“以图为主 / 图文并重” `Segmented`（有文字时才显示）。
`useSearch` 对相似模式使用 `useInfiniteQuery` 调 `/api/assets/{id}/similar`；普通模式调 `/api/search`。
`AssetCardView`：`buildApiUrl` 拼 thumb、`<img loading="lazy">`、名称、类型 `Tag`、目录 basename、`status !== "ready"` 时警告 `Tag`；点击打开详情。
`AssetDetailDrawer`：`Descriptions` 展示尺寸/大小/路径/状态/关联文件；`meta.animations` 用 `Tag` 列表；预览 `<img src={buildApiUrl(..., "preview")}>`（APNG 自动播放）；按钮“定位文件”（`revealPath(primary_path)`）、“复制路径”（`navigator.clipboard.writeText`）、“搜相似”。
App 组合：左侧目录选择写入 `workspaceId`；详情选中状态；拖放遮罩。

- [ ] **Step 4: 运行测试与类型检查**

Run: `pnpm --dir desktop test && pnpm --dir desktop typecheck`
Expected: 全部通过。

- [ ] **Step 5: 手动验证（引擎 + 样例目录）**

Scan 一个包含图片/APNG/Spine 的目录；输入“木箱”验证关键词命中；输入中文语义查询并观察排序；拖入一张图片验证以图搜图；打开详情验证 APNG 播放与“定位文件”。

- [ ] **Step 6: 提交**

```bash
git add desktop/src desktop/package.json pnpm-lock.yaml
git commit -m "feat(desktop): search, filters, image query and asset detail"
```

---

### Task 16: 模型下载界面与降级提示

**Files:**
- Create: `desktop/src/renderer/src/features/models/ModelPanel.tsx`
- Create: `desktop/src/renderer/src/features/models/ModelBanner.tsx`
- Create: `desktop/src/renderer/src/features/models/useModelStatus.ts`
- Create: `desktop/src/renderer/src/shared/formatBytes.ts`
- Modify: `desktop/src/renderer/src/app/App.tsx`
- Modify: `desktop/src/renderer/src/features/settings/SettingsDrawer.tsx`
- Test: `desktop/src/renderer/src/shared/formatBytes.test.ts`

**Interfaces:**
- Produces: `formatBytes(n: number): string`（`0 B`、`1.0 KB`、`753.2 MB`）。
- Produces: `useModelStatus()`：`useQuery(["models"])` 每 5s 轮询 + SSE `model_state`/`model_progress` 更新本地进度；返回 `{status, progress, download, pause, retry}`。
- UI：设置抽屉内模型卡片显示名称、版本、大小、状态、进度条（下载中）、错误文本、按钮（下载/暂停/重试）；搜索框下方 `ModelBanner` 在 `missing/error` 时提示“语义模型未就绪，仍可关键词浏览”，带“去下载”按钮；`ready` 时隐藏。
- 事件 `model_state`、`model_progress` 驱动 `queryClient.invalidateQueries(["session"])` 与搜索失效，避免 ready 后仍显示降级提示。

- [ ] **Step 1: 写失败测试**

```ts
it("formats bytes", () => {
  expect(formatBytes(0)).toBe("0 B");
  expect(formatBytes(1024)).toBe("1.0 KB");
  expect(formatBytes(753196934)).toBe("718.3 MB");
});
```

- [ ] **Step 2: 运行确认失败**

Run: `pnpm --dir desktop test`
Expected: FAIL。

- [ ] **Step 3: 实现模型界面**

模型 API 客户端：`models.list()`、`models.download(id)`、`models.pause(id)`、`models.retry(id)`。状态文案映射：`missing=未下载`、`downloading=下载中`、`paused=已暂停`、`verifying=校验中`、`loading=加载中`、`ready=已就绪`、`error=失败`。下载中每 500ms 由 SSE 更新；断线时轮询兜底。错误文本直接展示后端 message。

- [ ] **Step 4: 运行测试与类型检查**

Run: `pnpm --dir desktop test && pnpm --dir desktop typecheck`
Expected: 全部通过。

- [ ] **Step 5: 提交**

```bash
git add desktop/src
git commit -m "feat(desktop): model download UI and degraded mode notice"
```

---

### Task 17: 打包配置、样例脚本与端到端验收

**Files:**
- Create: `desktop/electron-builder.yml`
- Create: `scripts/make_samples.py`
- Modify: `docs/development.md`（补齐模型下载、验收步骤、已知限制）
- Modify: `docs/conventions.md`（如实现中出现偏差，回写规范）
- Test: 全量测试与手动验收清单

**Interfaces:**
- `scripts/make_samples.py`：在给定目录生成 `样例/` 子目录：`木箱.png`、`火焰.png`、`墙面海报.png`、`anim_呼吸火焰.png`（APNG 3 帧）、`hero.json` + `hero.atlas` + `hero.png`（Spine，动画 `idle/run`）。使用 Pillow，不依赖外网。
- `electron-builder.yml`：`appId: com.assetfinder.desktop`，`productName: AssetFinder`，win `nsis`、mac `dmg`、linux `AppImage`；`files` 仅含 `out/**`、`package.json`。**不配置** PyInstaller 侧车打包（设计文档非目标），但在 `docs/development.md` 说明发版前必须补侧车打包，否则安装包无法启动引擎。

- [ ] **Step 1: 写样例生成脚本**

Run: `uv run --project engine python scripts/make_samples.py "$TEMP/assetfinder-samples"`
Expected: 输出 6 个素材文件，路径可直接在 UI 中添加。

- [ ] **Step 2: 全量自动测试**

Run: `uv run --project engine pytest engine/tests -v`
Run: `pnpm --dir desktop test`
Run: `pnpm --dir desktop typecheck`
Run: `pnpm --dir desktop build`
Expected: 全部退出码 0；pytest 无 failed，前端 vitest 全通过，tsc 无错误，electron-vite build 成功。

- [ ] **Step 3: 端到端手动验收**

启动 `pnpm --dir desktop dev`，依次验证：

1. 添加 `$TEMP/assetfinder-samples`，状态栏从 0/6 到 6/6；目录统计正确（2 图片 + 1 APNG + 1 Spine；atlas PNG 不被单独计入）。
2. 搜索“木箱”：关键词命中；清空搜索能浏览全部。
3. 搜索“火焰”或“海报”：语义结果把对应图片排在前面（需模型就绪）。
4. 点击图片详情：预览、尺寸、路径正确；“定位文件”打开资源管理器；“复制路径”可用。
5. APNG 卡片显示三格缩略图；详情页播放动图。
6. Spine 详情显示 `idle/run` 动画名与图集预览；`hero.png` 不在图片结果中单独出现。
7. 拖入/粘贴一张参考图：出现图片 chip，结果按视觉相似度排序；“图文并重”切换后结果变化。
8. 添加重复/嵌套目录：UI 显示“目录与已有素材库重叠”，不产生第二个条目。
9. 索引中暂停/继续：进度停止并恢复；搜索界面全程可操作。
10. 删除目录后：源文件仍在，索引与缩略图清空；重启应用不会重新出现。
11. 关闭实时监听：新增文件不自动出现；重新开启后自动索引。
12. 重启应用：增量扫描不重复处理未变资产（日志与耗时可见）。
13. 模型下载：暂停/重试/校验可用；下载中断后重试续传。
14. 断网（模型已就绪）：搜索、浏览、以图搜图均正常。

- [ ] **Step 4: 文档收尾与清理**

把验收中发现的限制写进 `docs/development.md`（例如 `.skel` 无动画列表、Spine 无运行时播放、安装包暂不含引擎）。删除临时调试代码、未使用依赖与死代码；核对错误文案。

- [ ] **Step 5: 提交**

```bash
git add desktop/electron-builder.yml scripts docs
git commit -m "chore: add packaging config and end-to-end acceptance docs"
```

---

## 自检记录

- 规格覆盖：PRD 3.1（Task 2/14）、3.2（Task 3/4/6）、3.3（Task 7/11/16）、3.4（Task 6/12/14）、3.5（Task 9/10/15）、非功能（Global Constraints + Task 6/12/17）、以图搜图（Task 10/15）均有对应任务。
- Review Focus 对应测试：大目录/不阻塞（Task 6 状态与 runner 测试、Task 12 防抖）；中文两字关键词（Task 9）；路径越界/符号链接（Task 4/6）；模型异常（Task 7/8/11）；损坏/超大/APNG 异常（Task 5/6）。
- 类型一致性：`AssetCard` 在 Task 6/9 定义并复用；`SearchRequest/SearchPage` 在 Task 9 定义，Task 10/15 只扩展不重命名；`VectorStore`/`Embedder` 签名在 Task 8 固定，Task 9/11 复用。
- 遗留：`electron-builder` 仅配置壳打包；PyInstaller 侧车打包明确为后续阶段，文档中标注。