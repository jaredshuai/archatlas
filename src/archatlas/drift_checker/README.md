# drift_checker：LikeC4 模型 × 源码 import 的确定性漂移对账（Spike）

> 状态：`exploration`（登记于 [docs/ARTIFACTS.md](../../../docs/ARTIFACTS.md) §3）。一次性验证代码，不是实现基准。
> 术语按 [GLOSSARY.md](../../../GLOSSARY.md)：`observed`、`declared`、`Architecture Drift`。

## 1. 这个 Spike 验证什么

路线 B 的关键门槛是 [VISION §4.4](../../../docs/VISION.md#44-gono-go-验收问题清单) 的 **Q5**：故意只改代码、不改地图时，系统能否提示 `Architecture Drift`。
本 Spike 用三份公开合成夹具回答它：Python 的 `examples/mini-shop/`、TypeScript 的 `examples/mini-web/` 与 Java 的 `examples/mini-billing/`。

| 问题 | 结论 | 用例所在 |
|---|---|---|
| 只改代码不改图，能否抓出？ | 能，并指向新增代码的精确文件与行号 | [tests/test_drift_checker.py](../../../tests/test_drift_checker.py) |
| 只删代码不改图，能否抓出？ | 能，并指出模型里过时声明的行号 | 同上 |
| 模块内部互调会不会误报？ | 不会 | 同上 |
| 基线是否零漂移？ | 是：Python 8 条、TS 5 条、Java 5 条跨模块依赖全部 `matched` 且带有效证据 | 同上、[tests/test_js_imports.py](../../../tests/test_js_imports.py)、[tests/test_java_imports.py](../../../tests/test_java_imports.py) |
| 注释或字符串里写假的 import 会不会误报？ | 不会（行注释、块注释、单双引号字符串、模板字面量、正则字面量、Java 文本块） | `test_js_imports.py`、`test_java_imports.py`、[tests/test_mutations.py](../../../tests/test_mutations.py) |
| 大仓不想每次全量重扫，增量对账与全量结论一致吗？ | 一致；前提不成立时自动退回全量并写明原因 | `test_mutations.py`（三语言参数化） |
| 真实演进场景下有没有假绿？ | 受控的 11 类变更里没有，包括重命名、跨模块移动、未跟踪的新文件、整目录删除 | 同上 |

**范围说明**：这是在合成夹具上的机制可行性验证，不是 VISION 要求的真实仓库验收。它只说明「确定性对账能抓出漂移」这一机制成立，不说明真实项目上的维护成本可接受。

## 2. 运行

```powershell
# 自动化测试（198 个用例）
uv run pytest -v

# 全量对账，默认输出 Markdown，无漂移时退出码为 0
uv run python -m spikes.drift_checker --repo examples/mini-shop --model examples/mini-shop/arch/model.c4
uv run python -m spikes.drift_checker --repo examples/mini-web --model examples/mini-web/arch/model.c4
uv run python -m spikes.drift_checker --repo examples/mini-billing --model examples/mini-billing/arch/model.c4

# 增量对账：只核验相对某个 git 引用有变更的文件所在模块
uv run python -m spikes.drift_checker --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --changed-since HEAD

# 增量对账：直接给出变更文件（路径相对当前目录）
uv run python -m spikes.drift_checker --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --changed-files examples/mini-shop/orders/service.py

# 结构化输出
uv run python -m spikes.drift_checker --repo examples/mini-web --model examples/mini-web/arch/model.c4 --format json

# 用真实 LikeC4 解析器校验模型（需要 Node.js；不在仓库内产生文件）
npx likec4 validate examples/mini-shop/arch
npx likec4 validate examples/mini-web/arch
npx likec4 validate examples/mini-billing/arch
```

## 3. 对账规则

### observed 层：代码事实（[observed.py](observed.py)）

**Python**：用标准库 `ast` 静态解析全部 `.py` 文件，不导入、不执行被扫描的代码。

- 能识别 `import a.b`、`from a.b import c`、`from a import b`（子模块）、函数体内的延迟 import、相对 import。
- 被导入的模块名在源码树里找不到任何已知前缀时，视为标准库或第三方包，不计入。
- `statement` 是 `ast.unparse` 的还原文本。

**TS/JS**（[js_imports.py](js_imports.py)）：词法级扫描 `.ts` `.tsx` `.js` `.jsx` `.mjs` `.cjs`，不是解析器。
先把注释、字符串字面量、模板文本和正则字面量抹成空白（保留换行与位置），再在剩下的代码上识别语句，所以注释或普通字符串里的 `import` 文字不会误报。

- 能识别五种语句：`import ... from '...'`（含 `import type` 与多行写法）、`import '...'`、`export ... from '...'`、`import('...')`、`require('...')`（含 `require.resolve` 与 TS 的 `import x = require('...')`）。
- 说明符映射到模块的规则：
  - 相对说明符（`./`、`../`）按路径规范化，**不检查目标文件是否存在**——语句写在哪里就记在哪条边上，模块内改名不影响结论；但目标一级目录下必须当前有源码，目录被整个删掉时这条 import 不再构成对它的依赖；
  - 裸说明符只有首段与 `--repo` 下某个一级源码目录同名时才算内部依赖（等价于 baseUrl 解析），其余一律视为外部包；
  - 越出 `--repo` 或指向仓库根目录散文件的说明符不计入。
- `statement` 是语句的原文切片（到说明符为止，连续空白折叠为单个空格），`line` 是语句关键字所在行。
- 字符串、块注释或模板字面量未闭合时直接报错（退出码 `1`）：此时扫描已经失步，结果不可信。

**Java**（[java_imports.py](java_imports.py)）：词法级扫描 `.java`，不是解析器。
先把行注释、块注释、字符串字面量、文本块（三个双引号包围的多行字符串）与字符字面量抹成空白（保留换行与位置），再在剩下的代码上识别声明。

- 能识别 `import a.b.C;`、`import static a.b.C.m;`、`import a.b.*;`、`import static a.b.C.*;`，以及 `package a.b.c;` 声明。
- 模块映射只看 import 目标的**首段**：`billing.CalcService` 与 `billing.internal.Helper` 都归 `billing`，`billing.*` 也归 `billing`。首段不是 `--repo` 下的一级源码目录时视为外部包——`java.*`、`javax.*`、`jakarta.*` 与三方包因此自然排除，不需要维护排除清单。
- 项目内部包名必须以一级目录名开头（夹具用 `package billing;` 而非 `com.example.billing`），这是与 Python / TS 夹具一致的约定；采用公司域名为前缀的真实仓库需要另行映射，本 Spike 未处理。
- `statement` 是声明原文（连续空白折叠为单个空格），`line` 是 `import` 关键字所在行。
- 注释、字符串、文本块或字符字面量未闭合时直接报错（退出码 `1`）。
- 已知盲点：**只看 import 声明**。代码里用全限定名引用（`invoice.Invoice x = ...`）而不 import 时观测不到；通过反射、SPI、依赖注入发生的依赖同样不可见。

三种语言共用的规则：

- 模块 = `--repo` 的一级目录。依赖的双方属于**不同**一级目录，才算一条跨模块依赖；模块内部互调不记录。
- 每条依赖都带 `file:line` 证据。

### declared 层：模型声明（[model.py](model.py)）

- 解析 `model { ... }` 里的元素与关系；`specification`、`views` 等其他顶层块整体跳过。
- **模块归属**：`link` 指向 `--repo` 一级目录的元素是模块元素，它的所有后代元素都归属该模块。`link` 相对 `.c4` 文件所在目录。
- **模块绑定是声明，不随目录的存亡而变。** 目录被整个删掉时绑定依然有效，它的声明边会因代码里再无对应事实而被报成 `missing_in_code`。
- 关系两端分属不同模块 → 一条 declared 跨模块依赖。同一模块内的关系，或任一端点没有绑定模块（如外部参与者），不参与对账，列入 `not_reconciled` 并写明原因。

### 对账（[report.py](report.py)）

| 分类 | 含义 | 附带的证据 |
|---|---|---|
| `matched` | declared 与 observed 一致 | 模型行号 + 代码 `file:line` |
| `undeclared_dependency` | 代码里存在、模型未声明：架构违规 | 代码 `file:line` |
| `missing_in_code` | 模型声明了、代码未观测到：图纸过时 | 模型行号 |

按 GLOSSARY §2.1 的红线，两层互不改写：报告只呈现差异，由人决定改代码还是改模型。

### 全量与增量（[changes.py](changes.py)）

- **全量**：比较所有模块的出边，`scope` 为 `full`。
- **增量**（`--changed-since <git-ref>` 或 `--changed-files <path ...>`）：只重新计算变更文件所在模块的出边，并与这些模块的 declared 出边对账，`scope` 为 `incremental`。其余模块列入 `skipped_modules`：它们的声明边既不算 `matched`，也**绝不**算 `missing_in_code`。

增量模式成立的前提是「其他模块的解析结果没有变」。一个模块的出边只会因自己文件的内容而变，除非下面三种情况之一发生；此时自动退回全量，并在 `fallback_reason` 里写明原因：

| 退回原因 | 为什么必须退回 |
|---|---|
| `model changed` | 模型文件在变更集里，declared 一侧整体失效 |
| `model is outside --repo, so its changes cannot be tracked` | 模型文件不在 `--repo` 内，无法通过 git 变更集跟踪它是否修改 |
| `module inventory changed` | 某个一级目录从没有源码变成有源码（或反过来），或者 Python 命名空间包（无顶层 `__init__.py`）增删了 `.py` 文件、顶层 `__init__.py` 发生增删：其他模块里指向它的 import 会从「外部包」变成「内部依赖」，或反之 |

变更集的定义：

- `--changed-since` 取 `git diff --name-status --no-renames` 相对给定引用的变更（已暂存、未暂存都算），**再加上未跟踪的新文件**（遵守 `.gitignore`）。`git diff` 看不到从未 `add` 过的文件，而一个新文件里的越界 import 恰恰最需要抓到。重命名按「删除 + 新增」列出，两头都会重算。
- `--changed-files` 把传入的路径按进程当前目录解析：仍存在的按修改处理，已不存在的按删除处理。调用方可传入「内容发生修改的既存文件」或「已被删除的文件路径」；要表达新增文件请用 `--changed-since`。

**增量模式的「无漂移」只对 `checked_modules` 成立。** 别的模块里早已存在的漂移不会出现在报告里，看报告时要同时看 `skipped_modules`。

## 4. 退出码

| 退出码 | 含义 |
|---|---|
| `0` | 对账完成，没有漂移 |
| `2` | 对账完成，发现漂移 |
| `1` | 对账没有完成：参数错误、模型无法解析、源码无法扫描、取不到 git 变更集 |

「没跑成」和「有漂移」用不同退出码，CI 里才能区分。

## 5. JSON 结构

基线运行 `--format json` 的输出开头（逐字；`matched` 的后 7 条略）：

```json
{
  "repo": "examples/mini-shop",
  "model": "examples/mini-shop/arch/model.c4",
  "scope": "full",
  "checked_modules": [
    "inventory",
    "notifications",
    "orders",
    "payments",
    "shared"
  ],
  "skipped_modules": [],
  "changed_files": [],
  "fallback_reason": null,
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

- `scope`：`full` 或 `incremental`；
- `checked_modules`：本次重新计算并核验了出边的模块；
- `skipped_modules`：模型里有、但本次没有核验的模块（全量模式为空）；
- `changed_files`：触发本次对账的变更文件，相对 `--repo`；
- `fallback_reason`：请求了增量却退回全量的原因，多个原因用 `; ` 连接；
- 边的 `source` / `target`：来源模块、目标模块（一级目录名）；
- `declared[]`：`source`、`target` 为元素全限定名，`line` 为关系在模型中的行号；
- `observed[]`：`file`、`line`、`statement`、`imported`（Python / Java 为点分模块名，TS/JS 为仓库内路径）；
- `not_reconciled[]`：`source`、`target`、`line`、`reason`（`intra-module` 或 `endpoint not bound to a module`）。

## 6. 实测输出

### 基线

Python（节选：报告头 + 前两条 matched，其余略）：

```markdown
# Drift report

- repo: `examples/mini-shop`
- model: `examples/mini-shop/arch/model.c4`
- scope: full
- checked_modules: inventory, notifications, orders, payments, shared
- result: no drift
- edges: declared 8, observed 8, matched 8, undeclared_dependency 0, missing_in_code 0

## matched (8)

### inventory -> notifications
- declared: `minishop.inventory.reservation -> minishop.notifications.dispatcher` 'alerts low stock' (examples/mini-shop/arch/model.c4:130)
- observed: `inventory/reservation.py:2` `from notifications.dispatcher import NotificationDispatcher`

### inventory -> shared
- declared: `minishop.inventory.stock_book -> minishop.shared.ids` 'generates adjustment ids' (examples/mini-shop/arch/model.c4:145)
- declared: `minishop.inventory.reservation -> minishop.shared.events` 'records reservations' (examples/mini-shop/arch/model.c4:148)
- observed: `inventory/reservation.py:3` `from shared.events import LowStockDetected, StockReserved`
```

TypeScript（节选：报告头 + 第一条 matched）。五种语句写法的证据分布在各条边上，这一条里能看到 `require(...)` 与内联 `type` 修饰符：

```markdown
# Drift report

- repo: `examples/mini-web`
- model: `examples/mini-web/arch/model.c4`
- scope: full
- checked_modules: account, catalog, checkout, shared
- result: no drift
- edges: declared 5, observed 5, matched 5, undeclared_dependency 0, missing_in_code 0

## matched (5)

### account -> shared
- declared: `miniweb.account.profile -> miniweb.shared.result` 'returns results' (examples/mini-web/arch/model.c4:155)
- declared: `miniweb.account.addresses -> miniweb.shared.logger` 'logs address changes' (examples/mini-web/arch/model.c4:158)
- declared: `miniweb.account.session -> miniweb.shared.storage` 'persists the session' (examples/mini-web/arch/model.c4:161)
- observed: `account/addresses.ts:2` `import { createLogger } from "../shared/logger"`
- observed: `account/profile.ts:2` `import { err, ok, type Result } from "../shared/result"`
- observed: `account/session.ts:3` `require("../shared/storage"`
```

### 同时制造两种漂移

把 Python 夹具复制为 `mini-shop/`，做两处改动、不动模型：

1. 在 `inventory/stock.py` 新增一个函数，函数体内 `from payments.gateway import PaymentGateway` 并调用；
2. 整块删除 `orders/service.py` 里的 `_notify`。

输出中的路径相对副本目录（节选：报告头 + 两个漂移分类，7 条 matched 与 `not_reconciled` 略），退出码 `2`：

```markdown
# Drift report

- repo: `mini-shop`
- model: `mini-shop/arch/model.c4`
- scope: full
- checked_modules: inventory, notifications, orders, payments, shared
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

### 增量对账：只核验变更涉及的模块

把 TS 夹具复制为 `mini-web/` 并 `git init`、提交基线，然后在 `catalog/search.ts` 第 2 行插入 `import { CartService } from "../checkout/cart";`，运行 `--changed-since HEAD`（节选：报告头 + 漂移分类，中间 1 条 matched 略），退出码 `2`：

```markdown
# Drift report

- repo: `mini-web`
- model: `mini-web/arch/model.c4`
- scope: incremental
- checked_modules: catalog
- changed_files: catalog/search.ts
- skipped_modules (not verified this run): account, checkout, shared
- result: DRIFT
- edges: declared 1, observed 2, matched 1, undeclared_dependency 1, missing_in_code 0

Only the out-edges of checked_modules were compared; drift between other modules is not reported in this run.

## undeclared_dependency (1)

### catalog -> checkout
- observed: `catalog/search.ts:2` `import { CartService } from "../checkout/cart"`
```

全量对账在同一棵树上给出相同的漂移（`scope: full`，退出码 `2`）。

### 代码与模型同步更新：退回全量

在同一棵树上把这条依赖写进 `model.c4`，再运行 `--changed-since HEAD`（报告头，退出码 `0`）：

```markdown
# Drift report

- repo: `mini-web`
- model: `mini-web/arch/model.c4`
- scope: full (fallback from incremental: model changed)
- checked_modules: account, catalog, checkout, shared
- result: no drift
- edges: declared 6, observed 6, matched 6, undeclared_dependency 0, missing_in_code 0
```

## 7. 设计边界

1. **这是确定性的静态事实层，不是运行时追踪。** 它回答「源码里写了哪些 import」，不回答「运行时实际发生了哪些调用」。一次静态「可能调用」不等于运行时「确实调用」。
2. **已知盲点**：表现为漏报的——
   - 通过回调、事件总线、依赖注入、注册表发生的依赖，目标模块没有出现在 import 语句里就观测不到；
   - 说明符不是字面量的动态导入：`importlib.import_module(...)`、`import(variable)`、`require(variable)`；
   - 接口的「结构型满足」（不继承基类、只靠方法签名匹配）不产生 import；
   - TS 的路径别名（`@/...`、tsconfig `paths`）被当成外部包，项目若依赖别名，内部依赖会全部漏掉。

   表现为误报的——
   - TS 的环境声明：`.d.ts` 里 `declare module "x" { import ... }` 之中的 import 会被当成真实依赖；
   - 裸说明符恰好与某个一级目录同名的第三方包。
3. **TS/JS 提取器是词法级的，有两类已知的失步风险。** JSX 子文本没有被识别：`.tsx` / `.jsx` 里文本节点中的撇号可能被当成字符串开头，轻则吞掉后面的代码，重则触发「字符串未闭合」报错——两种夹具都不含 JSX。正则与除号的区分靠「前一个记号」这个启发式，`if (x) /re/.test(y)` 这种 `)` 后面紧跟正则的写法会被当成除号。
4. **粒度是一级目录 = 模块，只对账跨模块的边。** 模块内部的关系既不核验，也无法在这个粒度上核验。
5. **模块与目录的对应是模型显式声明的。** GLOSSARY 要求「实体 ≠ 目录」，所以不用目录名推断模块，而是由模型里的 `link` 绑定；没有任何 `link` 绑定到一级目录时直接报错。
6. **`TYPE_CHECKING` 块里的类型导入、`import type` 与真实 import 同样计入 observed**，不做区分。
7. **只支持 LikeC4 语法的一个子集**，超出子集直接退出码 `1`，绝不静默跳过。对账器**不是校验器**：它接受过真实 LikeC4 拒绝的模型（见下方保留字），所以对账应与 `likec4 validate` 一起跑。
8. **引用解析比 LikeC4 严格。** LikeC4 允许按「唯一后代名」跳级引用；本对账器只按嵌套路径逐级向外解析，解析不了就报错。猜错引用会把关系记到错误的模块上。
9. **增量模式只保证 `checked_modules` 的出边与全量一致。** 未核验模块的既有漂移不会出现在报告里。
10. **没有做的事**：不校验 `link` 指向的文件是否存在；没有排除目录的机制（`--repo` 应只指向被建模的源码）；只支持 Python 与 JS/TS 家族；未接入 CI 或 Hook。

### 与 ADR-0001 §3.4 的关系

ADR-0001 把「首版不自研编译器、LSP、跨语言解析器」列为非目标。本 Spike 的 TS/JS 提取器是约 300 行的词法级扫描，没有语法树，不是解析管线；它仍然朝着「自研跨语言解析」的方向走了一步。把它保留在 `spikes/` 里、状态为 `exploration`，是否仍在非目标边界内，需要维护者确认。

### 实测得到的 LikeC4 1.61.1 语法事实

写模型时用 `npx likec4 validate` 逐一验证过，容易被想当然的地方：

- `actor`、`system` 等内置元素 kind 需要先导入 preset 才可用；两份模型全部使用 `specification` 里自定义的 kind。
- `link` 的值是**不带引号**的 URI，写成 `link '../orders'` 是语法错误。
- `#` 不是注释而是标签前缀；注释只有 `//` 和 `/* */`。
- 父元素不能声明指向自己子元素的关系（`Invalid parent-child relationship`），嵌套本身已表达包含。
- `order`、`include`、`title` 是保留字，不能作元素名（`ordering`、`sort` 可以）。mini-web 的下单元素因此叫 `ordering`。
- `view x of <element>` 的局部视图用 `include *` 时会保留相邻元素；全局视图只写 `include *` 只显示顶层，需再加 `include miniweb.*` 才能展开到业务域。
- 两份夹具的全局视图在 `likec4 export json` 里聚合出的模块级边，与对账器的 declared 侧完全一致。

## 8. 与验收问题的对应

| VISION §4.4 | 本 Spike 给出的证据 | 性质 |
|---|---|---|
| Q4 改动后能否指出地图哪里变了、哪些未核验 | 增量报告列出 `checked_modules` 与 `skipped_modules`；前提不成立时写明退回原因 | 合成夹具上的机制验证 |
| Q5 故意只改代码不改地图时能否提示漂移 | 全量与增量下，两个方向的漂移都能检出，退出码非 `0`，证据到 `file:line`；Python 与 TS 各验证一遍 | 同上 |
| Q2 局部图是否保留必要的外部联系 | 四个钻取视图均包含相邻模块（经 `likec4 export json` 核对） | 同上 |
| Q3 点击连接能否跳到代码位置或设计声明 | 每条边同时携带 declared（模型行号）与 observed（`file:line`），层级显式 | 同上 |
| Q7 重命名、移动后逻辑身份是否连续 | 只覆盖到模块粒度：模块内重命名不产生漂移，跨模块移动的漂移能检出；模型元素的身份连续性未涉及 | 初步证据 |
| Q6、Q8（布局稳定性、理解成本） | 未涉及 | 不适用 |

## 9. 文件

| 路径 | 作用 |
|---|---|
| [observed.py](observed.py) | 源码树清单与跨模块依赖汇总：Python 用 AST，TS/JS 调用 js_imports |
| [js_imports.py](js_imports.py) | TS/JS 词法级提取器与说明符解析 |
| [model.py](model.py) | LikeC4 子集解析与模块归属 |
| [changes.py](changes.py) | 变更集（git diff、未跟踪文件、命令行路径）与全量 / 增量范围判定 |
| [report.py](report.py) | 对账、`Scope`、JSON 与 Markdown 渲染 |
| [cli.py](cli.py) | 参数与退出码 |
| [../../examples/mini-shop/](../../../examples/mini-shop/) | Python 合成夹具：5 个模块、18 个可运行的文件；[arch/model.c4](../../../examples/mini-shop/arch/model.c4) 为其架构模型 |
| [../../examples/mini-web/](../../../examples/mini-web/) | TypeScript 合成夹具：4 个模块、15 个 `.ts` 文件；[arch/model.c4](../../../examples/mini-web/arch/model.c4) 为其架构模型 |
| [../../tests/test_drift_checker.py](../../../tests/test_drift_checker.py) | Python 夹具的基础用例（15 个） |
| [../../tests/test_js_imports.py](../../../tests/test_js_imports.py) | TS/JS 提取器的单元测试与 TS 夹具基线（75 个） |
| [../../tests/test_mutations.py](../../../tests/test_mutations.py) | 临时 git 仓库里的受控变更测试，Python 与 TS 各一遍（31 个） |
