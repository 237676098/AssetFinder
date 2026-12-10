# MCP 集成

AssetFinder 在运行期间通过 stdio MCP 向 Codex CLI、Claude Code 暴露一个只读检索工具 `search_assets`。关闭窗口只是隐藏到托盘，MCP 仍然可用；托盘“退出”后应用停止，工具会返回未运行错误。

## 1. 能力与边界

- 只暴露一个工具 `search_assets`，避免模型在多个工具之间选择。
- 只读：不提供新增/删除素材库、触发扫描、VLM 标注或修改设置。
- 仅本机：MCP 桥和引擎都只访问 `127.0.0.1`。
- 引擎端口与 token 每次启动随机生成；桥通过 `engine-runtime.json` 自动发现，客户端不需要写死端口。
- 应用重启后桥会自动读取新端口/token，不需要重启 MCP 客户端。

## 2. 工具参数

| 参数 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `query` | string | 是 | 自然语言提示词；传空字符串表示按索引时间浏览 |
| `types` | string[] | 否 | 不传返回所有类型。`image` / `apng` / `spine`；`png` / `jpg` / `jpeg` / `webp` 等价于 `image` |
| `min_size` | number | 否 | 素材长边最小值（像素，含） |
| `max_size` | number | 否 | 素材长边最大值（像素，含） |
| `limit` | number | 否 | 返回数量，默认 12，最大 20 |

尺寸按 `max(width, height)` 计算；`min_size > max_size` 返回入参错误。未记录宽高的素材在设置任一尺寸边界时会被排除。尺寸与类型是 AND 关系。

> `["spine", "png"]` 等价于 `["spine", "image"]`，会返回 Spine 和所有图像类素材，不是严格只匹配 `.png` 扩展名。

## 3. 返回内容

工具先返回一段 JSON 文本：

```json
{
  "query": "宝箱",
  "types": ["spine", "image"],
  "total": 200,
  "items": [
    {
      "id": "…",
      "kind": "spine",
      "ext": "json",
      "display_name": "BX",
      "primary_path": "D:/assets/BX.json",
      "width": 512,
      "height": 512,
      "caption": "一个发光的紫色宝箱",
      "score": 0.47,
      "has_thumbnail": true
    }
  ]
}
```

随后对每个有缩略图的素材返回一段 `[thumbnail] asset_id=… name=…` 文本和一张 MCP image content（256px WebP）。缩略图缺失时 `has_thumbnail=false`，不返回图片。

- 模型支持图片输入时可以直接“看到”缩略图；Codex 对 MCP image content 的支持需要以实际版本为准，最坏情况是忽略图片，文本 JSON 与 `primary_path` 仍然完整。
- 不返回带 token 的 URL；`primary_path` 是本机绝对路径，供客户端定位或打开原文件。

## 4. Claude Code

打开 AssetFinder 设置页的“MCP 集成”，复制当前安装对应的 Claude Code 命令。命令形如：

```bash
claude mcp add --transport stdio --scope user \
  -e ASSETFINDER_RUNTIME_FILE="C:/Users/<you>/AppData/Roaming/assetfinder-desktop/engine-runtime.json" \
  assetfinder -- "<node>" "<server.mjs>"
```

也可以在项目中使用 `.mcp.json`，或用 `--mcp-config <file>` 加载临时配置。`.mcp.json` 中的项目级服务器需要先在 Claude Code 中批准。

验证：

```bash
claude mcp list
claude -p --allowedTools mcp__assetfinder__search_assets \
  "Call search_assets with query '宝箱' and limit 2."
```

## 5. Codex

设置页会生成 `~/.codex/config.toml` 片段：

```toml
[mcp_servers.assetfinder]
command = "<node>"
args = ["<server.mjs>"]
env = { ASSETFINDER_RUNTIME_FILE = "<userData>/engine-runtime.json" }
```

也可以用 CLI 注册：

```bash
codex mcp add assetfinder \
  --env "ASSETFINDER_RUNTIME_FILE=C:/Users/<you>/AppData/Roaming/assetfinder-desktop/engine-runtime.json" \
  -- "<node>" "<server.mjs>"
```

**审批策略：** Codex 在 `approval_policy = "never"` 时会拒绝需要审批的 MCP 工具调用（错误信息为 `MCP tool call requires approval, but approval policy is never`）。请使用允许审批的交互会话，或在自动化测试中显式绕过审批：

```bash
codex exec --skip-git-repo-check --dangerously-bypass-approvals-and-sandbox \
  "Call the assetfinder MCP tool search_assets with query '宝箱' and limit 2."
```

验证 MCP 是否已注册：

```bash
codex mcp list
```

## 6. 开发态

先构建 MCP 桥：

```bash
pnpm --dir desktop build:mcp
```

产物为 `desktop/out/mcp/server.mjs`；开发态设置页会生成 `node` + 该路径的配置。修改桥代码后重新执行 `build:mcp`，应用重启后生效。

## 7. 已知限制

- MCP 客户端与 AssetFinder 需要在同一系统环境；Claude Code 运行在 WSL 时无法直接使用 Windows 的 `resources/node/node.exe` 路径。
- 第一版只读，不提供详情、相似搜索、以图搜图或索引管理工具。
- 尺寸过滤是查询时过滤，被过滤的素材仍在索引中，其他查询仍可召回。
- 缩略图保持 256px WebP，不做二次缩小；省 token 优先减小 `limit`。

## 8. 故障排查

| 现象 | 处理 |
| --- | --- |
| 工具返回“AssetFinder 未运行，请先打开应用” | 打开 AssetFinder；关闭窗口到托盘不会停止服务 |
| 返回 401 / 连接被拒绝 | 运行时文件过期；重启 AssetFinder，桥会在下次调用时重新读取 |
| Codex 看不到工具 | `codex mcp list` 确认已注册，并检查 `approval_policy` |
| Claude Code 显示 pending approval | 在项目中批准 `.mcp.json` 服务器，或使用 `--mcp-config` |
| 图片没有出现在模型上下文 | 客户端可能不支持 MCP image content；文本 JSON 与路径仍然可用 |