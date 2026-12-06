# map_viewer：2D 交互活地图生成器（Spike）

> 状态：`exploration`（登记于 [docs/ARTIFACTS.md](../../../docs/ARTIFACTS.md) §3）。一次性验证代码，不是实现基准。
> 术语按 [GLOSSARY.md](../../../GLOSSARY.md)：`observed`、`declared`、`Architecture Drift`。

把 [archatlas/drift_checker](../drift_checker/README.md) 的对账结果与 LikeC4 模型的嵌套层级，渲染成一张**离线单文件**的 2D 交互活地图：总图看全局拓扑，点模块下钻内部结构，点连线直溯 `file:line` 证据，漂移边一眼可辨。

对齐 [ADR-0001](../../../docs/adr/0001-evidence-layers-and-mvp-boundary.md)：严格 2D、零外链、`declared` / `observed` / `not_reconciled` 三者样式互不混淆。

## 1. 运行

```powershell
uv run python -m spikes.map_viewer --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --out dist/mini-shop-map.html
uv run archatlas map --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --out dist/mini-shop-map.html --renderer legacy
```

`--renderer` 默认 `legacy`，就是上面这条 v0.1 离线 HTML，不需要 Node。`likec4` 改为调用官方 LikeC4 1.61.1 编译单文件（`--output-single-file --use-hash-history`），并强制做两道门禁：退出码之外还要扫描 stderr 里的假绿诊断，交付前还要去掉并复查 CSS `url(http`，并把官方包自带的 mermaid CDN 动态 import 改写成离线 stub。`guide` 用官方 `likec4 gen react` 加 `ReactLikeC4` 打一份左图右旁白的单文件 HTML（`injectFontCss={false}`），同样先过离线审计。`auto` 在本机没有 `npx` / `likec4` 时打印提示并回退到 `legacy`，不会改走 `guide`；CLI 存在但编译被门禁拒绝时不会回退。LikeC4 单次命令超过 300 秒按超时失败。

生成的 `dist/mini-shop-map.html` 在 `legacy` 下是**完全自包含**的单文件（模板、样式、脚本、数据全部内嵌，不引用任何 CDN 或字体），双击即可在浏览器中打开。`/dist/` 已加入 `.gitignore`，生成物不入库。

退出码：`0` 成功；`1` 参数错误、模型无法解析、源码语法错误，或 `likec4` 门禁失败（stderr 以 `error:` 开头，并附结构化诊断）。

## 2. 界面结构

```text
┌──────────────────────────────────────────────────────────────────┐
│ ArchAtlas  repo · model   总图 / orders      [全部][仅看漂移][隐藏 shared]  [⟲][◐] │
├──────────────────────────────────────────────────────────────────┤
│ declared 8 · observed 8 · matched 8 · undeclared 0 · missing 0 · nr 5   图例 │
├──────────────────────────────────────────────┬───────────────────┤
│                                              │ orders → payments │
│   画布：分层有向布局，缩放 / 平移 / 重置      │ matched · 已核验   │
│   模块卡片 + 带箭头连线 + 证据数徽章          │ Declared (3)      │
│                                              │  …模型行号…       │
│                                              │ Observed (5)      │
│                                              │  orders/api.py:2  │
│                                              │  from … import …  │
│                                              │ 诊断：一致         │
├──────────────────────────────────────────────┴───────────────────┤
│ ▸ Not Reconciled · 未参与对账（5）                                │
└──────────────────────────────────────────────────────────────────┘
```

### 2.1 总图（Overview）

- **布局**：分层有向布局（Sugiyama 简化版）。模块按"最长路径层级"分列，列内按出度排序；连线是带箭头的贝塞尔曲线，跨列长边抬高弧度绕过中间卡片。不是力导向图，节点位置由依赖关系决定，稳定可预期。
- **卡片**：显示 kind、模块名、元素数、模型 `description`（按显示宽度截断）。`shared` 用灰色边框标记。
- **连线分层**：

| 状态 | 样式 | 含义 |
|---|---|---|
| `matched` | 绿色实线 + 证据数徽章 | 模型声明与代码观测一致 |
| `undeclared_dependency` | **红色加粗实线** + 徽章 + "⚠ 违规" | 代码有、图没有：架构违规 |
| `missing_in_code` | **橙色虚线** + 虚线边框徽章 | 图有、代码没有：图纸过时 |

- **摘要条**：`declared / observed / matched / undeclared_dependency / missing_in_code / not_reconciled` 六个计数；右侧图例。
- **筛选**：全部 / 仅看漂移（隐藏 matched 边与无关节点）/ 隐藏 shared。
- **视角**：滚轮缩放、拖拽平移、"⟲ 重置"一键回到适配视图。
- **主题**：浅色工程白底 / 深色一键切换。

### 2.2 下钻（Drill-down）

点击任意模块卡片进入该模块的局部视图：

- **左列**：当前模块（顶部）+ 它在模型里的直接子元素（其下，按模型嵌套顺序）。子元素只显示短名，全限定名见右侧面板。
- **右列**：与当前模块直接相连的外部模块（虚线边框 + "外部"标记），均匀分布在画布边缘，**保留上下文**，不变成孤立清单。
- **边**：跨模块边沿用总图的三种分层样式；模块内关系（如 `api -> place_order`）使用独立的 `intra`（灰色虚线）样式，面板明确标注 `not_reconciled · 模块内关系（未参与对账）`，不被伪装成 `matched`。
- **面包屑**：`总图 / <module>`，点击"总图"一键返回。

### 2.3 证据面板

点击连线，右侧分三栏展示：

1. **Declared · 设计声明**：关系标题、元素全限定名、`.c4` 模型行号；
2. **Observed · 代码事实**：每条 import 的精确 `file:line` 与还原后的语句原文（等宽字体）；
3. **诊断**：`undeclared_dependency` 提示"两层互不改写，由人决定改代码还是补声明"；`missing_in_code` 提示可能原因（代码已删、回调/动态导入不可见）；`matched` 给出声明数与证据数。

点击模块卡片或子元素：显示描述、出边/入边列表及每条的状态与证据数。

### 2.4 Not Reconciled 面板

右侧底部可折叠列表，列出**未参与对账**的关系及原因（`intra-module` 模块内关系、`endpoint not bound to a module` 外部参与者），带模型行号。它们不被伪装成已核验。

## 3. 数据来源

全部由 `archatlas/drift_checker` 提供，生成器不自行对账：

| 数据 | 来源 |
|---|---|
| 跨模块边与分类、`summary`、`notReconciled` | `load_declared` + `extract_observed` + `reconcile` |
| 元素树（嵌套子元素、`link`、行号） | 复用 `drift_checker.model` 的同一套词法 / 语法 / 模块绑定逻辑（[model_tree.py](model_tree.py)） |
| 模块内关系 | 模型中两端同属一个模块的关系 |
| 元素 `description` | 基于 `drift_checker.model.tokenize` 的词法遍历按 FQN 提取（解析器不保留非 link 属性值） |

## 4. 设计边界

1. **静态快照**：HTML 生成后数据固定，不随源码变化；重新运行命令即可刷新。这是刻意的——地图可以像图纸一样被归档、分享、对比。
2. **只读**：生成器只读源码与模型，不修改任何文件。
3. **布局是确定性的**：同一输入总产生同一布局，便于前后对比；代价是不处理超大规模图（当前只针对模块级，节点数在十几个以内）。
4. **模块内关系不参与对账**：它们只用于视图，以独立 `intra`（灰色虚线）样式展示并在面板中明确标注 `not_reconciled`；跨模块对账的权威结果仍是 `check_drift` / `drift_checker`。
5. **没有做的事**：不做 3D；不嵌入源码内容（只给 `file:line`）；不做搜索；支持 Python 与 TS/JS 源码（均复用 `drift_checker.observed`），但不做 Git Diff 增量视图（始终展示全量快照）。

## 5. 文件

| 路径 | 作用 |
|---|---|
| [cli.py](cli.py) | 参数与退出码 |
| [generate.py](generate.py) | 组装数据模型、注入模板生成单文件 HTML |
| [model_tree.py](model_tree.py) | 复用 drift_checker 解析器提取元素树与全部关系 |
| [template.html](template.html) | 页面结构、CSS 变量与深浅主题 |
| [viewer.js](viewer.js) | 布局算法、渲染、交互、证据面板 |
| [../../tests/test_map_viewer.py](../../../tests/test_map_viewer.py) | 7 个用例：基线生成与零外链、TS 夹具、注入违规依赖、删除依赖、参数/源码异常退出码、占位符安全 |
