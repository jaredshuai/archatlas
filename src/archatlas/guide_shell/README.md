# guide_shell：ReactLikeC4 单文件薄导览壳

`archatlas map --renderer guide` 会调用这里的 Vite 工程，产出一份双击即开的 HTML。

- 图是官方 LikeC4 1.61.1 的 `likec4 gen react` 加上 `ReactLikeC4`
- 必须传 `injectFontCss={false}`，页面使用系统中文无衬线字体，不拉取 jsDelivr 字体
- 右栏读取同目录的 `guide-manifest.json`。没有这份文件时，只从 `.c4` 的视图标题抽出旁白
- 视图状态在内存里，并用 hash 记住当前视图，不需要 HTTP 服务

不要手写 `showDiagramTitle` 或 `onEdgeHover`：1.61.1 的 `ReactLikeC4` 没有这两个 prop。点击节点走 `onNodeClick`，换视图走 `onNavigateTo`。

本地依赖用 pnpm 安装在本目录的 `node_modules`（不入库）。Python 测试不跑这次构建。
