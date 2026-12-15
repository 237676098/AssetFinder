# 开发规范

## 1. 总体

- 可读性第一；宁可多一个语义清晰的模块，不要一个包揽所有逻辑的大文件。
- 不造轮子：优先使用成熟库（Pillow、watchdog、sqlite-vec、Ant Design）。
- 相关逻辑放在一起；按业务环节分目录（`indexing/`、`search/`、`models/`），不要按技术层平铺。
- 不留废弃代码、过时注释、错误描述；重构时同步删除旧路径。
- 文档先行：规范、架构、开发说明放在 `docs/`。

## 2. Python

- 版本 3.11+；依赖由 `uv` 管理，`engine/pyproject.toml` 是唯一来源。
- 命名：模块/函数/变量 `snake_case`，类 `PascalCase`，常量 `UPPER_SNAKE`。
- 类型：公开函数写参数与返回类型；用 `dataclass(frozen=True)` 表达只读数据。
- 模块边界：`api/` 只做参数校验、鉴权与序列化；业务在 `core/`、`indexing/`、`search/`、`models/`。
- 错误：可预期错误用自定义异常（`WorkspaceError`、`PreviewError`、`ModelNotReady` 等）；API 层统一转成 `{code, message}`。
- 数据库：短事务，`with db.connect()`；禁止跨请求共享连接；WAL 模式。
- 日志：`logging`，模块级 logger；对外错误信息中文、可行动；内部堆栈进日志。
- 文件操作：`pathlib.Path`；读取用户路径前先 `resolve()` 并校验边界。
- 测试命名：`test_<行为>`；一个测试只验证一个行为；使用真实临时文件/数据库，模型与下载器可用夹具替代。

## 3. TypeScript / React

- 严格模式 `strict: true`；不使用 `any`（无法避免时局部 `unknown` + 收窄）。
- 组件文件名 `PascalCase.tsx`；hooks `useXxx.ts`；纯函数按领域命名。
- 数据请求集中在 `shared/apiClient.ts` 与各自 feature 的 hooks；组件不拼 URL。
- 共享类型放 `shared/types.ts`，字段与引擎 JSON 完全一致；不要重复定义。
- UI 文案中文；状态、错误、空态必须可理解、有下一步动作。
- 样式优先 Ant Design 组件与主题令牌，不写一次性内联样式堆叠。

## 4. 提交

Conventional Commits：`feat(scope): ...`、`fix(scope): ...`、`chore(scope): ...`、`test(scope): ...`、`docs(scope): ...`。

每个任务一个提交；提交前必须运行该任务指定的测试命令并通过。不提交模型文件、数据集、临时目录。

## 5. 验证

- 引擎：`uv run --project engine pytest engine/tests -v`
- 前端：`pnpm --dir desktop test`、`pnpm --dir desktop typecheck`
- 构建：`pnpm --dir desktop build`
- 涉及 UI 数据流的改动，除自动测试外还要按 `docs/development.md` 的手动验收步骤跑一遍关键路径。