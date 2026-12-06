# guide：三层控密导览契约

`archatlas init --layered` 写出两份一起看的候选文件：

- `.c4`：LikeC4 模型。跨模块边仍是源码里的 import，所以 `archatlas check` 应当零漂移。`specification` 里 application 用 `size xl` / `textSize lg`，module 用 `size lg` / `textSize lg`，subpackage 用 `size md` / `textSize md`。大屏小窗口会把整张总览缩进视口，图内字号靠这几项拉开。
- `guide-manifest.json`：给下一刀导览壳读的只读数据。schemaVersion 是 `archatlas.guide/0.3`；`0.2` 的契约照常可读（没有新增的两段即为空）。

人话句子一律是 `inferred`。这个生成器没有写入 `confirmed` 的路径。目录和 import 路径另外标 `sourceEvidence: observed`，避免「文件在这里」被说成「职责已经确认」。

## 视图

| `layer` | 画面 | 预算 |
|---|---|---|
| `overview` | 应用容器 + 全部一级模块 | 最多 8 个节点、8 条边。容器算一个节点。超了就在 `nodeBudget.passed` 里写失败，不删模块装成合格总图 |
| `module` | 一个模块、它的直接子包（放得下才全部放上），以及放得下的邻居 | 最多 8 / 8，边的 kind 只能是 `biz`。子包放不下就整组改去 L2，避免只展开一部分兄弟 |
| `subpackage` | 模块和它的下一级目录 | 不套 8 节点上限 |
| `story` | 只在 manifest 里占位，不生成 dynamic view | 空视图。嵌套 actor 会让 LikeC4 1.61.1 打出错误但退出码仍是 0 |
| `audit` | 工程体检入口 | 不套 8 节点上限，也不往总图上加边 |

`nodeBudget.countSource` 是 `projected`：这是生成器自己数的，不是 `likec4 export json` 的布局结果。`predicateLint` 另查两件 LikeC4 会静默做错的事：L0/L1 里 `include **` 和 `include -> *` 同时出现，以及父元素和部分子元素一起 include 却没有 `include parent.*`。

每张视图有 `narration`（一句人话）、`nodeIds`（这一屏上的节点，薄壳不用再解析 `.c4`）和 `recommendedNext`（下一步去哪张视图）。

L1 模块视图只保留至少一端是当前模块的边。邻居和邻居之间的边会从 manifest 里拿掉，并在 `.c4` 里写成 `exclude`，避免图上还画着无关连线。

## 节点

`nodes` 以 id 为键。`module:orders` 这种 id 的 `responsibility` 是占位句，`evidence` 为 `inferred`。`sourcePaths` 是该目录下的源码相对路径。

## diagnostics

- `cycles`：模块图上的强连通分量（含自环）。成员和内部边的证据是 `observed`。
- `reverseEdges`：从终点还能走回起点的边，同样是 `observed`。
- `godModules`：入度至少 3，并且不少于其他模块数 60%（向上取整）的模块。
- `drift`：`undeclared` / `missing` / `forbidden`。`forbidden` 只统计模型里写了 `// archatlas:forbid a -> b`、而且代码里确实有这条 import 的情况。

`needsConfirmation` 原样保留 init 已经列出的待确认事项。

## 业务流转与状态机（0.3）

`0.3` 在 `0.2` 之上加了两段**人工或 Agent 撰写**的契约。生成器不创造它们，只在重新生成时原样保留并校验：

- `flows`：一条业务流转，含 `id` / `title` / `summary` / `evidence` / `viewId` / `lanes` / `steps`。`lanes` 是角色、子系统或模块泳道；`steps` 是有序步骤，`from` / `to` 可以写模型元素全限定名或泳道 id，`kind` 取 `sync|async|return|event`。
- `stateMachines`：挂在 `moduleId` 或 `viewId` 下的局部实体状态机，含 `states`（`initial|normal|terminal|error`）与 `transitions`（`from` / `to` / `event` / `guard`）。

两条硬规则：

1. **引用必须存在**。步骤端点、非角色泳道成员和状态机挂载点都必须能在 `model.c4` 里找到；只有 `kind: actor` 的外部角色可以指向模型之外。元素改名后行为图不会静默脱节。
2. **证据不伪造**。步骤与静态依赖的核对结论写进 `observedMatch`：`matched`（代码里真有这条跨模块 import）、`conceptual_only`（外部角色、模块内调用或代码里没有该依赖）、`missing_in_model`（端点在模型里找不到）。`confirmed` 仍然只能由人写入，生成器一律拒绝。

`archatlas guide-check --model <model.c4>` 只读核对这两段与模型：0 引用都在 / 2 有引用缺失 / 1 出错。渲染 `--renderer guide` 时会再核一次，把 `observedMatch`、端点标签和状态机挂载位置写进交给前端的契约副本。**注意：同一份 `guide_shell` 不能被两个 `map --renderer guide` 并发构建**，生成目录是共享的。
