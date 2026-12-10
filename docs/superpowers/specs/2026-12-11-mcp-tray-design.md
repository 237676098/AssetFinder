# AssetFinder MCP 只读服务与关闭到托盘

日期：2026-12-11
状态：已实现（2026-12-11）
关联：`docs/architecture.md`、`docs/superpowers/specs/2026-12-04-assetfinder-design.md`

## 1. 背景与现状

目标是让 Codex CLI、Claude Code 这类主流 MCP 客户端在 AssetFinder 运行期间直接检索本地素材库；第一版只读。

当前进程与关闭行为：

- Electron main 启动时拉起 Python 引擎（FastAPI/uvicorn），绑定 `127.0.0.1` 随机端口，携带随机 token（`desktop/src/main/engine.ts`）。
- Renderer 通过 HTTP + SSE 访问引擎；引擎同时承载索引、检索、模型与 VLM。
- 点击窗口关闭按钮后，窗口销毁；Windows/Linux 触发 `window-all-closed` 并 `app.quit()`（`desktop/src/main/index.ts:76`）；`before-quit` 停止引擎进程（`desktop/src/main/index.ts:82`）。macOS 关闭窗口后应用继续驻留。
- 因此现状下“关闭即退出”，引擎和 MCP 能力都会消失。

引擎本身已经是独立的本机 HTTP 服务，检索只是其中一个模块（`engine/assetfinder/search/service.py`）。MCP 只需要做协议适配，不需要改检索算法或存储。

## 2. 目标与非目标

### 目标

- 以 stdio MCP 服务暴露只读检索能力，兼容 Codex CLI 与 Claude Code。
- **第一版只暴露一个工具 `search_assets`**：按提示词批量取回候选素材，返回类型、路径与缩略图，供模型查看和筛选。
- 应用运行期间（包括窗口隐藏到托盘）MCP 可用；真正退出后不可用，并给出可行动的错误。
- 点击关闭按钮最小化到托盘；托盘提供“显示主窗口 / 退出”；单实例第二次启动能唤回隐藏窗口。
- 客户端配置由设置页生成可复制的命令/片段，不自动改写用户配置。
- 不引入新的独立部署服务；检索算法不变，只为多类型筛选做小范围参数扩展。

### 非目标

- 不做 HTTP MCP 端点，也不把 MCP 挂进 FastAPI。
- 不暴露写操作：新增/删除 workspace、触发扫描、VLM 标注、修改设置。
- 第一版不提供详情、相似、以图搜图等额外工具，避免模型在工具之间选择。
- 不做严格扩展名过滤：`png/jpg/jpeg/webp` 作为 `image` 的别名，会匹配整个图像类别。
- 尺寸过滤只做查询时过滤，不做扫描/索引时排除；只按像素长边，不按文件大小（KB/MB）或面积。
- 不做 MCP Resources / Prompts，只做 Tools。
- 不做局域网或跨机访问，只监听本机。
- 第一版不自动写入 `~/.claude.json` 或 `~/.codex/config.toml`。
- 不做开机自启、最小化到任务栏、托盘角标等扩展。

## 3. 方案对比与选择

### 3.1 MCP 承载方式

| 方案 | 做法 | 优点 | 缺点 |
| --- | --- | --- | --- |
| A. 引擎内 HTTP MCP | FastMCP mount 到现有 FastAPI，暴露 `/mcp` | 无额外进程 | 随机端口/随机 token 需要动态配置；Claude Desktop 等客户端对远程 HTTP + 自定义 header 支持不一致 |
| B. 独立 stdio 桥 | 随应用分发 Node 桥，stdio 实现 MCP，转调引擎 HTTP | 兼容 Codex/Claude Code 等所有 stdio 客户端；端口/token 对客户端透明 | 多一个轻量进程；每次调用多一次本机 HTTP 往返 |
| C. Electron main 内嵌 HTTP MCP | main 进程起 Streamable HTTP，转调引擎 | 可额外暴露窗口级能力 | 仍要解决端口/配置分发，且 main 进程承担协议服务职责 |

**选择 B。** 目标客户端都以 stdio 为主，B 的客户端兼容性最好，且不需要改 Python 引擎或打包链路中的引擎部分。

### 3.2 托盘行为

| 方案 | 做法 | 取舍 |
| --- | --- | --- |
| T1. 关闭即隐藏（默认） | 点 X 只隐藏窗口，托盘常驻，托盘菜单退出 | 符合“关闭后最小化到托盘”的诉求；需要首次提示，避免用户以为没退 |
| T2. 设置可切换 | 在 T1 基础上增加“关闭时最小化到托盘”开关 | 多一个设置项与状态迁移，第一版不必 |

**选择 T1。** 第一版固定为关闭隐藏，托盘菜单提供明确退出；若后续有反馈再加设置。

## 4. 详细设计

### 4.1 进程与数据流

```text
Codex CLI / Claude Code
        │ stdio (MCP)
        ▼
assetfinder-mcp (Node, resources/node + resources/mcp/server.mjs)
        │ 读取 engine-runtime.json 得到 baseUrl + token
        │ HTTP (X-AssetFinder-Token)
        ▼
Python 引擎 127.0.0.1:<随机端口>
        ├─ /api/search          文本/空查询检索
        └─ /api/assets/{id}/thumb  批量取缩略图
```

Electron main 负责引擎生命周期与运行时发现文件；Renderer 只负责展示配置片段。MCP 桥不依赖 Electron API。

### 4.2 运行时发现文件

- 路径：`path.join(app.getPath("userData"), "engine-runtime.json")`，与默认数据目录一致。
- 内容：

```json
{
  "baseUrl": "http://127.0.0.1:54321",
  "token": "…",
  "pid": 12345,
  "version": "0.1.0",
  "startedAt": "2026-12-11T10:00:00.000Z"
}
```

- 写入时机：`startEngine()` 等到 `/api/session` 成功后写入；采用“临时文件 + rename”的原子写，避免客户端读到半截内容。
- 删除时机：`before-quit` 停止引擎后删除；异常退出留下的旧文件由桥在请求失败时兜底。
- 权限：尽力设置 `0o600`；Windows 下依赖用户目录 ACL。文件中的 token 等同本机访问凭据。
- 桥每次工具调用前重新读取该文件，因此应用重启换端口/token 后无需重启 MCP 客户端。
- 未注入 `ASSETFINDER_RUNTIME_FILE` 时的兜底顺序：`%APPDATA%/assetfinder-desktop/engine-runtime.json` → `%APPDATA%/AssetFinder/engine-runtime.json`（macOS/Linux 对应 `appData` 下的同名目录）。不修改应用名、不迁移现有数据；设置页生成的配置始终显式注入路径。
- 文件不存在或请求连接失败时，工具返回可读错误：“AssetFinder 未运行，请先打开应用”。

### 4.3 MCP 桥

- 源码：`desktop/src/mcp/`，TypeScript，使用官方 `@modelcontextprotocol/sdk` 与 `zod`。
- 构建：`esbuild` 打包为单文件 `desktop/out/mcp/server.mjs`（`--platform=node --format=esm`），不依赖运行时 `node_modules`。
- 传输：`StdioServerTransport`。
- 运行参数：通过环境变量 `ASSETFINDER_RUNTIME_FILE` 指定发现文件，由设置页生成的客户端配置注入；未提供时按平台默认 userData 路径推断。
- HTTP 客户端：
  - 统一携带 `X-AssetFinder-Token`。
  - 单次请求超时 30 秒；错误统一转成 MCP `isError` 文本。
  - 响应体是 FastAPI 的 `{detail: {code, message}}` 时提取 `message`。
- 引擎仅扩展多类型筛选参数，检索算法与存储不变。

### 4.4 唯一工具：`search_assets`

第一版只暴露这一个工具。目的不是让模型逐条探索，而是**按提示词一次取回一批候选素材**，让模型直接看图和路径后做筛选。

入参：

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `query` | `string` | 是 | 自然语言提示词；引擎支持空字符串浏览，但工具描述鼓励传关键词 |
| `types` | `string[]` | 否 | 不传 = 所有类型。取值 `image` / `apng` / `spine`；同时接受 `png` / `jpg` / `jpeg` / `webp` 作为 `image` 的别名 |
| `min_size` | `number` | 否 | 素材长边最小值（像素，含） |
| `max_size` | `number` | 否 | 素材长边最大值（像素，含） |
| `limit` | `number` | 否 | 默认 12，范围 1–20 |

类型语义：

- 引擎内部 kind 只有 `image`、`apng`、`spine`；`image` 覆盖 png/jpg/jpeg/webp。
- `["spine", "png"]` 等价于 `["spine", "image"]`，会返回 Spine 和所有图像类素材，而不是严格只匹配 `.png` 扩展名。
- 结果同时返回 `kind` 与 `ext`，模型可自行区分文件格式。

尺寸过滤语义：

- 尺寸指**像素长边** `max(width, height)`，不是面积，也不是文件大小（KB/MB）。
- `min_size` / `max_size` 都是可选的闭区间；只传一个时只限制一侧；`min_size > max_size` 返回入参错误。
- 与 `types` 是 AND 关系：例如 `types=["spine"]` + `min_size=256` 表示只要长边 ≥ 256 的 Spine。
- 未记录宽高的素材在设置了任一尺寸边界时视为不满足，直接排除；两个边界都不传则不过滤。
- **查询时过滤，不是索引时排除。** 被过滤的素材仍然留在索引里，其他查询仍可召回；如果确实需要在扫描阶段就跳过，属于另一个全局设置，不在本版范围。
- 关键词/浏览路径由 SQLite 精确过滤；语义路径从 LanceDB 取候选后按宽高过滤（MCP 的 `limit` 最多 20，而语义检索本来就会取 Top 200 候选，足够覆盖）。

返回：

- 第一个 text content 是一段 JSON：

```json
{
  "query": "……",
  "types": ["spine", "image"],
  "total": 37,
  "items": [
    {
      "id": "…",
      "kind": "spine",
      "ext": "json",
      "display_name": "hero",
      "primary_path": "D:/assets/hero/hero.json",
      "width": 512,
      "height": 512,
      "caption": "一个持剑的角色",
      "score": 0.83,
      "has_thumbnail": true
    }
  ]
}
```

- 随后按 `items` 顺序，对每个 `has_thumbnail=true` 的条目返回一段 `[thumbnail] asset_id=… name=…` 文本 + MCP image content（256px WebP）。
- 缩略图缺失时不返回图片，只用 `has_thumbnail=false` 标注。
- 不返回任何带 token 的 URL；`primary_path` 是本机绝对路径。

关于缩略图：

- **能返回，而且值得返回。** MCP 的 image content 会作为图像输入交给模型，模型不需要再读文件；Claude Code 支持这种返回。
- 代价是上下文与传输体积。引擎缩略图是 256px WebP，单张约百级 token；默认 12 张约 1k 级 token，上限 20 张，成本可控。
- Spine 的 `primary_path` 是骨架 JSON，缩略图是模型唯一能直接“看到”的视觉表示；APNG 缩略图只是其中一帧，动态信息仍需打开原文件。
- Codex CLI 对 MCP image content 的支持需要实测；最坏情况是忽略图片，文本与路径仍然完整，不影响筛选。

缩略图尺寸与 token（v1 决定）：

- 保持引擎现有的 256px WebP，**不做二次缩小**。
- token 成本由解码后的像素面积决定，不由文件体积决定。边长减半，面积约变为 1/4；但不同模型有最小开销或分块策略（例如 OpenAI 高细节按 512px 分块，256px 与 128px 可能都只算一块），实际省得少甚至不省。
- 256px 对图标、按钮、Spine 角色已经偏低；再降到 128px 会损失细节和可辨认性。APNG 的缩略图还只是其中一帧。
- 如果确实要省 token，优先减小 `limit`（线性减少图片数量），而不是降分辨率；后续有需要再加 `thumbnail_size` 参数，建议下限 160px。
- 压缩质量或格式只影响传输体积，不影响 token 数。

实现要点：

- 引擎 `POST /api/search` 扩展多类型与尺寸过滤：
  - `SearchFiltersBody` 增加 `kinds: list[str] | None`、`min_size: int | None`、`max_size: int | None`；
  - `SearchFilters` 用 `kinds: frozenset[str] | None` 表达，SQL 与 LanceDB 都用 `IN (...)`；
  - 尺寸条件用 `max(coalesce(a.width, 0), coalesce(a.height, 0))` 生成 SQL 子句；
  - 语义路径在 SQLite 水合后按 `max(width, height)` 过滤候选，再交给关键词加成与排序；
  - 现有 UI 传单个 `kind` 的路径继续兼容，服务端归一化。
- 桥用一次检索请求拿到候选，再按需并发拉取缩略图（最多 `limit` 张）。
- 语义模型未就绪时，文本检索退化为关键词检索，`semantic=false` 原样透传。
- 不修改 LanceDB 表结构，避免全量重建向量索引。

### 4.5 客户端配置生成

设置页新增“MCP 集成”区域，通过新的 IPC `mcp:info` 从 main 获取：

```text
{ nodePath, serverPath, runtimeFile, claudeCodeCommand, codexConfig }
```

路径规则：

- 打包态：`resources/node/node.exe` + `resources/mcp/server.mjs`。
- 开发态：`node` + 仓库内 `desktop/out/mcp/server.mjs`。
- 两种形态都注入 `ASSETFINDER_RUNTIME_FILE=<userData>/engine-runtime.json`。
- 生成命令/片段时统一用正斜杠路径（`C:/Users/...`），避免 TOML basic string 的反斜杠转义与 shell 引号问题；Windows 的 Node 与 CreateProcess 均接受正斜杠。

展示内容：

- Claude Code（用户级）：

```bash
claude mcp add --transport stdio --scope user \
  -e ASSETFINDER_RUNTIME_FILE="<userData>/engine-runtime.json" \
  assetfinder -- "<node>" "<server.mjs>"
```

- Codex（`~/.codex/config.toml`）：

```toml
[mcp_servers.assetfinder]
command = "<node>"
args = ["<server.mjs>"]
env = { ASSETFINDER_RUNTIME_FILE = "<userData>/engine-runtime.json" }
```

- 每段提供“复制”按钮；不自动写配置文件，避免覆盖用户已有配置。
- 页面说明：MCP 仅在 AssetFinder 运行期间可用，退出应用后工具会返回未运行错误。

### 4.6 托盘与窗口生命周期

新增 `desktop/src/main/tray.ts`，由 `index.ts` 在窗口创建后初始化。

状态与行为：

- `isQuitting`：仅托盘“退出”、`before-quit`、macOS `Cmd+Q` 时置为 `true`。
- 窗口 `close` 事件：若 `!isQuitting`，`event.preventDefault()` 并 `hide()`；首次关闭时发一次系统通知（`Notification.isSupported()` 时），提示“已最小化到托盘，右键托盘图标可退出”。
- 托盘菜单：
  - “显示主窗口”：`show()` + `focus()`。
  - “退出”：置 `isQuitting = true` 后 `app.quit()`。
- 托盘图标单击/双击：显示并聚焦窗口；右键菜单由 `setContextMenu` 提供。
- `second-instance`（`desktop/src/main/index.ts:47`）：隐藏状态下也要 `show()` 再 `focus()`。
- `activate`（macOS，`desktop/src/main/index.ts:70`）：窗口存在则显示，不存在才创建。
- `window-all-closed`（`desktop/src/main/index.ts:76`）：不再直接退出；应用由托盘驻留。真正退出统一走 `isQuitting`。
- 退出顺序：`isQuitting` → 停止引擎 → 删除运行时发现文件 → 销毁托盘 → 退出。
- 托盘图标资源：新增 `desktop/resources/tray.png`（32×32，Windows/Linux）与 `trayTemplate.png`（macOS 模板图），通过 electron-builder `files` 打包，主进程用 `app.getAppPath()` 定位。
- Windows 通知需要 `app.setAppUserModelId`，使用 electron-builder 的 `appId`。

### 4.7 打包与构建

- `desktop/package.json`：
  - 新增依赖 `@modelcontextprotocol/sdk`、`zod`。
  - 新增脚本 `build:mcp`（esbuild 打包）。
  - `build` 改为 `electron-vite build && pnpm build:mcp`，确保 esbuild 产物不被 electron-vite 清理。
- `desktop/electron-builder.yml`：
  - `extraResources` 增加 `from: out/mcp`、`to: mcp`。
  - `files` 增加托盘图标资源。
- 复用现有 `build/node`（`scripts/package_app.py` 的 `stage_node`）与 `extraResources` 的 `resources/node`，不新增 Node 运行时。
- 开发态先执行 `pnpm --dir desktop build:mcp`；MCP 客户端配置指向 `desktop/out/mcp/server.mjs`。

### 4.8 安全边界

- 引擎与 MCP 桥都只访问 `127.0.0.1`，不监听外部网卡。
- 运行时发现文件包含 token，放在用户 userData 目录并尽力限制权限。
- 工具只读；不提供删除、索引、设置修改能力。
- 工具结果会包含本机绝对路径（`primary_path`），这是让客户端定位素材的必要信息，需在文档中说明。

## 5. 验收标准

### MCP

- 应用启动后，`engine-runtime.json` 存在且内容可解析。
- Claude Code 中 `claude mcp list` 能看到 `assetfinder`，且只暴露 `search_assets` 一个工具。
- Codex 使用生成的 `config.toml` 片段后能调用同一工具。
- 不传 `types` 返回所有类型；传 `["spine", "image"]` 只返回这两类；`["spine", "png"]` 中的 `png` 正确映射到 `image`。
- `min_size` / `max_size` 按长边闭区间过滤；只传一侧、两侧都传、`min_size > max_size`、未知宽高素材的用例都有测试覆盖。
- 尺寸与类型是 AND 关系；被尺寸过滤的素材在其他查询中仍可召回（证明不是索引时排除）。
- 返回数组包含 `kind`、`ext`、`primary_path`、`width`、`height`、`caption`、`score`；缩略图作为 image content 返回，缺失时 `has_thumbnail=false`。
- 默认 `limit=12`，超过 20 被拒绝或截断；空查询浏览与 `semantic` 透传正确。
- 关闭窗口到托盘后，工具仍可用；托盘“退出”后返回“AssetFinder 未运行，请先打开应用”。
- 应用重启后，无需重启 MCP 客户端即可继续调用（桥重新读取发现文件）。
- 入参校验、类型归一化、缩略图拉取、错误信息均有测试覆盖。
- 只读：代码中不存在对 workspace/索引/设置写接口的调用。

### 托盘

- Windows 点击关闭按钮：窗口隐藏，进程与引擎仍在运行。
- 托盘“显示主窗口”能恢复窗口；托盘“退出”能停止引擎并退出进程。
- 首次关闭出现一次通知，同一进程生命周期内不重复打扰。
- 应用隐藏时再次启动，已运行实例的窗口被唤回。
- macOS 关闭窗口后应用驻留，`activate` 能恢复窗口，`Cmd+Q` 正常退出。

### 回归

- `pnpm --dir desktop test`
- `pnpm --dir desktop typecheck`
- `uv run --project engine pytest engine/tests -v`
- `pnpm --dir desktop build`
- 按 `docs/development.md` 手动跑一遍“启动 → 检索 → 关闭到托盘 → 从托盘恢复 → 退出”。

## 6. 风险与已知限制

- MCP SDK 仍在演进：实现时锁定版本，桥与测试一起升级。
- 不同客户端对 MCP image content 支持不一致：文本 JSON 中的 `primary_path` 与 `has_thumbnail` 作为兜底。
- 类型别名会放宽到整个 `image` 类别；若必须严格按 `.png` 过滤，需要后续给引擎增加扩展名筛选。
- Claude Code 运行在 WSL 时无法直接使用 Windows 的 `resources/node/node.exe` 路径：第一版不专门适配，文档标注“客户端需与 AssetFinder 在同一系统环境运行”。
- Linux 托盘依赖桌面环境的 StatusNotifier/AppIndicator 支持：尽力而为，Windows 为主验收平台。
- 随机 token 每次启动变化：桥每次调用重读发现文件解决；若客户端缓存了进程，仍能自动恢复。

## 7. 实施顺序

1. 引擎多类型筛选（`kinds`）与尺寸过滤（`min_size`/`max_size`）及测试，保持现有单 `kind` 调用兼容。
2. 运行时发现文件的写入/删除与原子写。
3. `desktop/src/mcp/` 桥、`search_assets` 工具、缩略图返回、错误映射与单元测试。
4. 托盘生命周期与窗口行为。
5. 设置页“MCP 集成”与配置片段生成（`mcp:info` IPC）。
6. 打包配置、文档更新与端到端验收。

## 8. 由我做出的默认决定

- MCP 采用 stdio 桥（方案 B），不采用引擎内 HTTP 端点。
- 第一版固定“关闭即隐藏到托盘”，不提供设置开关。
- 客户端配置只生成可复制片段，不自动改写用户配置。
- 工具只读，且第一版只有 `search_assets`；不做详情、相似、以图搜图工具，也不包含任何写操作。
- `types` 接受数组，`png/jpg/jpeg/webp` 作为 `image` 的别名；不做严格扩展名过滤。
- 尺寸过滤是查询时的像素长边闭区间（`min_size`/`max_size`），不是索引时排除，也不按文件大小或面积。
- 缩略图默认随检索结果以 MCP image content 返回，保持 256px WebP、不做二次缩小，默认 `limit=12`、上限 20；缺失时用 `primary_path` 兜底。
- 省 token 优先减 `limit`，不降分辨率；压缩质量/格式只影响传输体积。
- 不修改应用名或迁移 userData；运行时文件靠显式注入 + 双目录兜底发现。
- 工具结果不返回带 token 的 URL。
- 生成的客户端配置统一使用正斜杠路径。
