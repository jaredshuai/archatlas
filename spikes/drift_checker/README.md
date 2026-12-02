# drift_checker：LikeC4 模型 × 源码 import 的确定性漂移对账（Spike）

> 状态：`exploration`（登记于 [docs/ARTIFACTS.md](../../docs/ARTIFACTS.md) §3）。一次性验证代码，不是实现基准。
> 术语按 [GLOSSARY.md](../../GLOSSARY.md)：`observed`、`declared`、`Architecture Drift`。

## 1. 这个 Spike 验证什么

路线 B 的关键门槛是 [VISION §4.4](../../docs/VISION.md#44-gono-go-验收问题清单) 的 **Q5**：故意只改代码、不改地图时，系统能否提示 `Architecture Drift`。
本 Spike 用一份公开合成夹具 `examples/mini-shop/` 回答它，结论全部由 [tests/test_drift_checker.py](../../tests/test_drift_checker.py) 固化：

| 问题 | 结论 | 用例 |
|---|---|---|
| 只改代码不改图，能否抓出？ | 能，并指向新增代码的精确文件与行号 | `test_new_inventory_to_payments_dependency_is_reported_as_undeclared` |
| 只删代码不改图，能否抓出？ | 能，并指出模型里过时声明的行号 | `test_removed_orders_to_notifications_dependency_is_reported_as_missing` |
| 模块内部互调会不会误报？ | 不会（绝对、相对模块、相对包三种写法） | `test_intra_module_imports_are_not_drift` |
| 基线是否零漂移？ | 是，8 条跨模块依赖全部 `matched` 且带有效证据 | `test_baseline_has_no_drift_and_every_matched_edge_has_valid_evidence` |

另外 `test_fixture_runs_end_to_end` 会在进程内实际运行夹具（下单、缺货拒绝、取消、对账），证明夹具是能真实运行的代码，而不只是能被 AST 解析的文本。

**范围说明**：这是在合成夹具上的机制可行性验证，不是 VISION 要求的真实仓库验收。它只说明「确定性对账能抓出漂移」这一机制成立，不说明真实项目上的维护成本可接受。

## 2. 运行

```powershell
# 自动化测试（15 个用例）
uv run pytest -v

# 对账：默认输出 Markdown，无漂移时退出码为 0
uv run python -m spikes.drift_checker --repo examples/mini-shop --model examples/mini-shop/arch/model.c4

# 结构化输出
uv run python -m spikes.drift_checker --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --format json

# 用真实 LikeC4 解析器校验模型（需要 Node.js；不在仓库内产生文件）
npx likec4 validate examples/mini-shop/arch
```

## 3. 对账规则

### observed 层：代码事实（[observed.py](observed.py)）

- 用标准库 `ast` 静态解析 `--repo` 下全部 `.py` 文件；不导入、不执行被扫描的代码。
- 模块 = `--repo` 的一级目录。import 的双方属于**不同**一级目录，才算一条跨模块依赖。
- 能识别的写法：`import a.b`、`from a.b import c`、`from a import b`（子模块）、函数体内的延迟 import、相对 import（`from .x import y`、`from . import x`）。
- 被导入的模块名在源码树里找不到任何已知前缀时，视为标准库或第三方包，不计入。
- 每条依赖都带 `file:line` 证据，指向 import 语句所在行。

### declared 层：模型声明（[model.py](model.py)）

- 解析 `model { ... }` 里的元素与关系；`specification`、`views` 等其他顶层块整体跳过。
- **模块归属**：`link` 指向 `--repo` 一级目录的元素是模块元素，它的所有后代元素都归属该模块。`link` 相对 `.c4` 文件所在目录。
- 关系两端分属不同模块 → 一条 declared 跨模块依赖。同一模块内的关系，或任一端点没有绑定模块（如外部参与者），不参与对账，列入 `not_reconciled` 并写明原因。

### 对账（[report.py](report.py)）

| 分类 | 含义 | 附带的证据 |
|---|---|---|
| `matched` | declared 与 observed 一致 | 模型行号 + 代码 `file:line` |
| `undeclared_dependency` | 代码里存在、模型未声明：架构违规 | 代码 `file:line` |
| `missing_in_code` | 模型声明了、代码未观测到：图纸过时 | 模型行号 |

按 GLOSSARY §2.1 的红线，两层互不改写：报告只呈现差异，由人决定改代码还是改模型。

## 4. 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 对账完成，没有漂移 |
| `2` | 对账完成，发现漂移 |
| `1` | 对账没有完成：参数错误、模型无法解析、源码语法错误 |

「没跑成」和「有漂移」用不同退出码，CI 里才能区分。

## 5. JSON 结构

基线运行 `--format json` 的输出开头（逐字；`matched` 的后 7 条略）：

```json
{
  "repo": "examples/mini-shop",
  "model": "examples/mini-shop/arch/model.c4",
  "modules": [
    "inventory",
    "notifications",
    "orders",
    "payments",
    "shared"
  ],
  "summary": {
    "declared": 8,
    "observed": 8,
    "matched": 8,
    "undeclared_dependency": 0,
    "missing_in_code": 0
  },
  "has_drift": false,
  "matched": [
    {
      "source": "inventory",
      "target": "notifications",
      "declared": [
        {
          "source": "minishop.inventory.reservation",
          "target": "minishop.notifications.dispatcher",
          "title": "alerts low stock",
          "line": 130
        }
      ],
      "observed": [
        {
          "file": "inventory/reservation.py",
          "line": 2,
          "statement": "from notifications.dispatcher import NotificationDispatcher",
          "imported": "notifications.dispatcher"
        }
      ]
    },
```

其后依次是 `undeclared_dependency: []`、`missing_in_code: []` 和 `not_reconciled`（5 项）。字段含义：

- 边的 `source` / `target`：来源模块、目标模块（一级目录名）；
- `declared[]`：`source`、`target` 为元素全限定名，`line` 为关系在模型中的行号；
- `observed[]`：`file`、`line`、`statement`、`imported`（解析到的内部模块）；
- `not_reconciled[]`：`source`、`target`、`line`、`reason`（`intra-module` 或 `endpoint not bound to a module`）。

## 6. 实测输出

### 基线

`uv run python -m spikes.drift_checker --repo examples/mini-shop --model examples/mini-shop/arch/model.c4`（节选：报告头 + 第 5、6 条 matched，其余略）：

```markdown
# Drift report

- repo: `examples/mini-shop`
- model: `examples/mini-shop/arch/model.c4`
- result: no drift
- edges: declared 8, observed 8, matched 8, undeclared_dependency 0, missing_in_code 0

## matched (8)

### orders -> notifications
- declared: `minishop.orders.place_order -> minishop.notifications.dispatcher` 'notifies customer' (examples/mini-shop/arch/model.c4:127)
- observed: `orders/service.py:41` `from notifications.dispatcher import NotificationDispatcher`

### orders -> payments
- declared: `minishop.orders.place_order -> minishop.payments.payment_gateway` 'charges' (examples/mini-shop/arch/model.c4:121)
- observed: `orders/service.py:4` `from payments.gateway import PaymentGateway`
```

### 同时制造两种漂移

把夹具复制为 `mini-shop/`，做两处改动、不动模型：

1. 在 `inventory/stock.py` 新增一个函数，函数体内 `from payments.gateway import PaymentGateway` 并调用；
2. 整块删除 `orders/service.py` 里的 `_notify`。

输出中的路径是相对副本目录的（节选：报告头 + 两个漂移分类，7 条 matched 与 `not_reconciled` 略），退出码 `2`：

```markdown
# Drift report

- repo: `mini-shop`
- model: `mini-shop/arch/model.c4`
- result: DRIFT
- edges: declared 8, observed 8, matched 7, undeclared_dependency 1, missing_in_code 1

## undeclared_dependency (1)

### inventory -> payments
- observed: `inventory/stock.py:9` `from payments.gateway import PaymentGateway`

## missing_in_code (1)

### orders -> notifications
- declared: `minishop.orders.place_order -> minishop.notifications.dispatcher` 'notifies customer' (mini-shop/arch/model.c4:127)
```

`inventory/stock.py:9` 正是新增的那一行 import。

## 7. 设计边界

1. **这是确定性的 AST import 事实层，不是运行时追踪。** 它回答「源码里写了哪些 import」，不回答「运行时实际发生了哪些调用」。一次静态「可能调用」不等于运行时「确实调用」。
2. **已知盲点**（都会表现为漏报，不会误报）：
   - 通过回调、事件总线、依赖注入、注册表发生的依赖，如果目标模块没有出现在 import 语句里，就观测不到；
   - 动态导入不可见：`importlib.import_module("...")`、`__import__`、字符串拼接的模块名；
   - 接口的「结构型满足」（不继承基类、只靠方法签名匹配）不产生 import，无法识别。
3. **粒度是一级目录 = 模块，只对账跨模块的边。** 模块内部的关系（如 `api -> place_order`）既不核验，也无法在这个粒度上核验。
4. **模块与目录的对应是模型显式声明的。** GLOSSARY 要求「实体 ≠ 目录」，所以这里不用目录名推断模块，而是由模型里的 `link` 绑定；没有任何 `link` 绑定到一级目录时直接报错。
5. **`TYPE_CHECKING` 块里的类型导入与真实 import 同样计入 observed**，不做区分。
6. **只支持 LikeC4 语法的一个子集**，超出子集直接退出码 `1`，绝不静默跳过——漏读一条已声明的关系会造成假的漂移结论。子集包括：自定义元素与任意嵌套；`description` / `technology` / `link` / `tags` 等属性；`a.b -> c.d 'title' { ... }`、`a -[kind]-> c.d`、元素体内省略来源的 `-> c.d`。
7. **引用解析比 LikeC4 严格。** LikeC4 允许按「唯一后代名」跳级引用（实测 `notifications.email` 能解析到 `notifications.dispatcher.email`）；本对账器只按嵌套路径逐级向外解析，解析不了就报错。因为猜错引用会把关系记到错误的模块上。
8. **没有做的事**：不校验 `link` 指向的文件是否存在；没有排除目录的机制（`--repo` 应只指向被建模的源码）；只支持 Python；未接入 CI 或 Hook。

### 实测得到的 LikeC4 1.61.1 语法事实

写模型时用 `npx likec4 validate` 逐一验证过，容易被想当然的地方：

- `actor`、`system` 等内置元素 kind 需要先导入 preset 才可用；本模型全部使用 `specification` 里自定义的 kind。
- `link` 的值是**不带引号**的 URI，写成 `link '../orders'` 是语法错误。
- `#` 不是注释而是标签前缀；注释只有 `//` 和 `/* */`。
- 父元素不能声明指向自己子元素的关系（`Invalid parent-child relationship`），嵌套本身已表达包含。
- `view x of <element>` 的局部视图用 `include *` 时会保留相邻元素；全局视图只写 `include *` 只显示顶层，需再加 `include minishop.*` 才能展开到业务域。

## 8. 与验收问题的对应

| VISION §4.4 | 本 Spike 给出的证据 | 性质 |
|---|---|---|
| Q5 故意只改代码不改地图时能否提示漂移 | 两个方向的漂移都能检出，退出码非 `0`，证据到 `file:line` | 合成夹具上的机制验证 |
| Q2 局部图是否保留必要的外部联系 | `orders`、`payments` 两个钻取视图均包含相邻模块（经 `likec4 export json` 核对） | 同上 |
| Q3 点击连接能否跳到代码位置或设计声明 | 每条边同时携带 declared（模型行号）与 observed（`file:line`），层级显式 | 同上 |
| Q6–Q8（稳定性、身份连续、理解成本） | 未涉及 | 不适用 |

## 9. 文件

| 路径 | 作用 |
|---|---|
| [observed.py](observed.py) | AST 提取 observed 跨模块 import |
| [model.py](model.py) | LikeC4 子集解析与模块归属 |
| [report.py](report.py) | 对账、JSON 与 Markdown 渲染 |
| [cli.py](cli.py) | 参数与退出码 |
| [../../examples/mini-shop/](../../examples/mini-shop/) | 合成夹具：5 个模块、18 个 Python 文件；[arch/model.c4](../../examples/mini-shop/arch/model.c4) 为其架构模型 |
