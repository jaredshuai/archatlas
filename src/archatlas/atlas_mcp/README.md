# atlas_mcp：最小只读 Atlas MCP Server（Spike）

> 状态：`exploration`（登记于 [docs/ARTIFACTS.md](../../../docs/ARTIFACTS.md) §3）。一次性验证代码，不是实现基准。
> 术语按 [GLOSSARY.md](../../../GLOSSARY.md)：`observed`、`declared`、`Architecture Drift`。

把 [archatlas/drift_checker](../drift_checker/README.md) 的确定性对账引擎封装成标准 MCP（Model Context Protocol，stdio JSON-RPC 2.0）**只读**工具，让 AI Agent 能直接查询架构总览、单模块上下文与实时漂移报告。目的是为 VISION §4.4 的 Agent A/B 对照实验（有图 vs 无图完成"找入口、查影响范围、解释模块关系"任务）准备查询接口。

**只读保证**：三个工具只读取源码文本与模型文件做 AST 解析，不导入、不执行被扫描的代码，不写入、不修改任何文件。`tests/test_atlas_mcp.py::test_tools_never_modify_inputs` 固化了这一保证。

## 1. 启动

```powershell
uv run python -m spikes.atlas_mcp
```

服务从 stdin 读取 JSON-RPC 2.0 消息，向 stdout 按行写出响应；stderr 留给诊断。入站消息支持两种分帧，可混用：

- 按行一条 JSON（MCP `2025-06-18` stdio 规范写法）；
- `Content-Length: <字节数>\r\n\r\n<body>`（可选兼容写法；长度按**字节**计，含多字节字符时按字节切分）。

出站统一按行一条 JSON。

## 2. 协议面

| 方法 | 行为 |
|---|---|
| `initialize` | 返回 `protocolVersion`（`2025-06-18`）、`capabilities.tools` 与 `serverInfo` |
| `notifications/initialized` | 通知，不回响应 |
| `tools/list` | 返回下表 3 个工具及其 JSON Schema |
| `tools/call` | 执行工具；参数缺失、路径不存在、模块不存在、模型无法解析均以 `isError: true` 返回明确消息 |
| `ping` | 返回 `{}` |
| 其他方法 | JSON-RPC 错误 `-32601 Method not found` |

未实现：resources、prompts、sampling、日志、进度通知。

## 3. 工具

三个工具共用两个路径参数，均在调用时校验：

| 参数 | 类型 | 说明 |
|---|---|---|
| `repo` | string | 源码根目录；必须已存在，模块边界由模型中 `link` 指向其一级目录的元素决定 |
| `model` | string | LikeC4 模型文件（`.c4`）；必须已存在 |

路径相对于服务进程的工作目录。`repo` 不是目录或 `model` 不是文件时返回 `isError: true`，不会猜测或回退到其他路径。

### 3.1 `get_architecture_overview(repo, model)`

返回模块列表、总览计数与每条边的证据数量。

```json
{
  "repo": "examples/mini-shop",
  "model": "examples/mini-shop/arch/model.c4",
  "modules": ["inventory", "notifications", "orders", "payments", "shared"],
  "summary": {
    "declared": 8,
    "observed": 8,
    "matched": 8,
    "undeclared_dependency": 0,
    "missing_in_code": 0
  },
  "has_drift": false,
  "edges": [
    { "source": "inventory", "target": "notifications", "declared_count": 1, "observed_count": 1 }
  ]
}
```

- `summary.declared` / `observed`：模型声明 / 代码观测到的跨模块依赖条数；
- `undeclared_dependency`：代码有、模型没有（架构违规）；`missing_in_code`：模型有、代码没有（图纸过时）；
- `has_drift`：以上两类任一非零；
- `edges[]`：全部边的精简形式，按来源、目标排序。

### 3.2 `get_module_context(repo, model, module)`

返回指定模块的入边（谁依赖它）、出边（它依赖谁），每条边带完整 `declared` 声明与精确 `observed` `file:line` 证据。

```json
{
  "repo": "examples/mini-shop",
  "model": "examples/mini-shop/arch/model.c4",
  "module": "payments",
  "incoming": [
    {
      "source": "orders",
      "target": "payments",
      "declared": [
        { "source": "minishop.orders.place_order", "target": "minishop.payments.payment_gateway", "title": "charges", "line": 121 }
      ],
      "observed": [
        { "file": "orders/service.py", "line": 4, "statement": "from payments.gateway import PaymentGateway", "imported": "payments.gateway" }
      ],
      "status": "matched"
    }
  ],
  "outgoing": [ "…同结构…" ]
}
```

- `declared[].line`：关系在模型文件中的行号；`observed[].file`/`line`：import 语句所在位置，路径相对 `repo`；
- `status`：`matched` / `undeclared_dependency` / `missing_in_code`，与 `check_drift` 的分类一致；
- `module` 不是模型绑定的模块时返回 `isError: true`，并列出可用模块，例如：`模块不存在：'ghost'；可用模块：inventory, notifications, orders, payments, shared`。

### 3.3 `check_drift(repo, model)`

返回完整结构化漂移报告，与 `drift_checker --format json` 的输出一致：

| 字段 | 含义 |
|---|---|
| `scope` | 对账范围（MCP 工具默认全量 `"full"`） |
| `checked_modules[]` | 本次核验出边的模块列表 |
| `skipped_modules[]` | 未参与本次核验的模块（全量模式下为空） |
| `changed_files[]` | 增量触发变更文件（全量模式下为空） |
| `fallback_reason` | 增量退回全量时的原因（全量模式下为 `null`） |
| `matched[]` | declared 与 observed 一致的边 |
| `undeclared_dependency[]` | 代码里存在、模型未声明；每条带 `observed` `file:line` |
| `missing_in_code[]` | 模型声明了、代码未观测到；每条带 `declared` 模型行号 |
| `not_reconciled[]` | 不参与对账的关系及原因（`intra-module`、`endpoint not bound to a module`） |
| `has_drift` | `undeclared_dependency` 或 `missing_in_code` 非空 |

每条边的结构同 3.2 中 `incoming[]` 的元素（不含 `status`，因为分类本身就是字段名）。

## 4. 在客户端中接入

### Claude Code / 其他支持 stdio MCP 的 Agent 客户端

```json
{
  "mcpServers": {
    "archatlas": {
      "command": "uv",
      "args": ["run", "python", "-m", "spikes.atlas_mcp"],
      "cwd": "/path/to/archatlas"
    }
  }
}
```

`cwd` 决定 `repo` / `model` 相对路径的解析基准；也可以在调用时直接传绝对路径。

### 手工验证（PowerShell）

```powershell
'{"jsonrpc":"2.0","id":1,"method":"tools/list"}' | uv run python -m spikes.atlas_mcp
```

## 5. 设计边界

1. **只读、无状态**：每次调用都重新读取并解析 `repo` 与 `model`，不缓存、不写盘。这意味着结果永远反映调用时刻的磁盘内容，代价是每次调用都是一次完整扫描；夹具规模下耗时可忽略。
2. **确定性**：结果完全由 `drift_checker` 决定，没有任何 LLM 参与。Agent 拿到的每条结论都是 `observed` / `declared` 层事实，不是 `inferred`。
3. **错误分两层**：协议层错误（未知方法、`params` 类型不对）走 JSON-RPC `error`；工具层错误（路径、模块、模型解析）走 `result.isError: true`，消息原样返回给模型，便于其自行纠正参数。
4. **工具描述里写明「只读」**，让客户端与模型能从 `tools/list` 直接识别工具性质。
5. **没有做的事**：不提供写工具（提案、确认等写路径留给后续设计，且按 GLOSSARY 红线 Agent 不得代写 `confirmed`）；不实现 resources / prompts；没有鉴权——它是本地 stdio 服务，边界由启动它的用户决定。

## 6. 文件

| 路径 | 作用 |
|---|---|
| [__main__.py](__main__.py) | 入口与 stdio 分帧（按字节处理 `Content-Length`） |
| [server.py](server.py) | 消息分发、工具 schema 与三个工具的实现 |
| [../../tests/test_atlas_mcp.py](../../../tests/test_atlas_mcp.py) | 22 个用例：握手与发现、三个工具语义、协议校验、路径边界、子进程真实链路（含多字节 UTF-8）、只读保证 |
