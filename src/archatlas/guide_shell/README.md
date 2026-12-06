# guide_shell：ReactLikeC4 单文件薄导览壳

`archatlas map --renderer guide` 会调用这里的 Vite 工程，产出一份双击即开的 HTML。

- 图是官方 LikeC4 1.61.1 的 `likec4 gen react` 加上 `ReactLikeC4`
- 必须传 `injectFontCss={false}`，页面使用系统中文无衬线字体，不拉取 jsDelivr 字体
- 右栏读取同目录的 `guide-manifest.json`。没有这份文件时，从 `.c4` 的视图标题抽出旁白，并按 include 谓词填上 `nodeIds`
- 地址栏里的坏 hash 和未知 `#viewId` 会回到默认总览，不会把整页停在白屏
- 视图状态在内存里，并用 hash 记住当前视图，不需要 HTTP 服务

不要手写 `showDiagramTitle` 或 `onEdgeHover`：1.61.1 的 `ReactLikeC4` 没有这两个 prop。点击节点走 `onNodeClick`，换视图走 `onNavigateTo`。

本地依赖用 pnpm 安装在本目录的 `node_modules`（不入库）。`pnpm run typecheck` 跑 `tsc --noEmit`。Python 测试不跑这次构建。

## 视觉层怎么改

`ReactLikeC4` 把图渲染在 shadow root 里，外层 CSS 进不去，所以画布样式分两处：

- `src/styles.css`：外壳的设计令牌（`--aa-*`）、顶栏、旁白栏、证据徽章。令牌会继承进 shadow root。
- `src/diagram.css`：注入 shadow root 的画布样式。由 `src/diagram-theme.ts` 的 `injectDiagramCss` 写进
  `div.likec4-view` 的 shadow root，`MutationObserver` 负责在 shadow root 被重建时补写。

改画布配色时优先改 `--aa-*` 令牌，不要在 `diagram.css` 里重复写死颜色，否则深浅主题会不一致。

覆盖 LikeC4 的调色板变量要加 `!important`：它用 `#id :is([data-likec4-color="x"])` 写变量，特异性高于类选择器。
容器节点的 `--_*-transparency` 写在 inline style 上，同样要 `!important`；但这两个变量的语义不是「透明度百分比」，
覆盖后边界会整个消失，默认值更安全。容器填充色不要写 `transparent`，LikeC4 会把它塞进 oklab 的 `color-mix`，
算出来是纯黑。

## 证据怎么画到图上

`applyEvidenceColors` 用 `DiagramApi.updateNodeData` / `updateEdgeData` 的 `color` 字段上色，不改渲染器，
也不用实验性的 `CustomizationProvider`。映射在 `src/guide-model.ts` 的 `EVIDENCE_META`：

| 证据层 | LikeC4 调色板 | 画面 |
|---|---|---|
| `observed` | `blue` | 节点左侧色条、连线颜色 |
| `declared` | `indigo` | 同上 |
| `inferred` | `amber` | 同上 |
| `confirmed` | `green` | 同上 |

节点 id 在图上是稳定的 LikeC4 全限定名，可以直接匹配。边的 id 是布局生成的不透明串，只能靠
`xyflow.getEdges()` 的端点反查，所以每次换视图都要重跑一遍上色。

## 画布与旁白的联动

`onInitialized` 拿到的 `DiagramApi` 是唯一联动入口，全部在 `src/diagram-theme.ts`：
`highlightNode` / `highlightEdge` / `unhighlightAll`。

点旁白卡片只高亮、不移动镜头。`centerViewportOnNode` 会把缩放直接拉到 100%，点一次卡片就丢掉整张总图的
心智地图；需要放大时用图上双击或左下角的适应画布控件。

## 本地热更新

在仓库根目录跑 `uv run python scripts/guide_dev.py`，它会先按生产同一套路径生成
`src/generated/likec4.generated.jsx` 和 `guide-manifest.json`，再起 Vite dev server。
模型改了之后在另一个终端跑 `uv run python scripts/guide_dev.py --generate-only`，
Vite 会靠 HMR 接住改动。脚本显式绑 `127.0.0.1`，因为 Vite 默认的 `localhost` 在 Windows 上常常只解析到 `::1`。

重新生成时如果 dev server 正在运行，可能看到一次 `[vite] Failed to reload`——
`likec4 gen react` 是先截断再写文件，Vite 可能读到半截内容。刷新页面即可，不是产物问题。

## 业务流转与局部状态机（0.3）

契约里有 `flows` 时，左栏出现「业务流转」分组。打开一条流转后，同一份步骤数据有两种读法：

- **拓扑步进**：`ReactLikeC4` 拓扑图 + 底部 `FlowStepStrip`（上一步 / 下一步、步骤号、起止与证据标签）；
- **时序泳道**：`SequenceDiagram.tsx` 用纯本地 React + SVG 画泳道色带、生命线、编号箭头，
  同步实线、异步 / 返回 / 事件虚线；点箭头同步右侧分步旁白。

右侧 `FlowPanel` 是流转读法下的分步旁白，和时序图共用 `flowStep`。键盘左右键在两种读法里都走步骤。
普通导航（面包屑、视图索引、历史按钮、外部 hash）会退出流转；程序自己同步 hash 时不会。

契约里有 `stateMachines` 且当前视图挂载了它时，旁白栏顶部出现「实体状态机」Tab。
`StateMachineWidget.tsx` 用纯本地 React + SVG 做分层布局：初态圆环、终态双框、异常态告警色，
迁移弧上写事件与守卫；点状态或弧线在下方看人话解释。顶层总览不挂状态机。

这些图全部是本地 React + SVG，不引 CDN、mermaid 或任何外部字体；`pnpm run typecheck` 必须保持 0 error。
