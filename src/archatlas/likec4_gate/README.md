# likec4_gate：官方编译的两道硬门禁

`archatlas map --renderer likec4` 调用 LikeC4 **1.61.1**（`npx -y likec4@1.61.1`，或本机 `likec4 --version` 必须含这个版本号）。编译通道在 `archatlas.map_viewer.likec4_render`。这里的两个函数不启动进程，单测可以直接喂文本。

## stderr 假绿

`scan_likec4_streams(stdout, stderr, exit_code)` 在退出码之外还看文本和 JSON：

- 文本里出现 `Sequence view does not support nested actors`、`Invalid parent-child relationship`、`Invalid reference`、`Could not resolve`，或单独的 `Invalid` / `error`，就算失败。1.61.1 对嵌套 actor 会打印这句，同时 `--json` 仍是 `{"valid": true}`，退出码也是 0。
- JSON 里的 `"errors": []` 不算失败。`valid: false`、非空 `errors`，或 `totalErrors > 0`（包括嵌套在 `stats` 里的计数）算失败。
- 退出码不是 0 也算失败。Vite 的 chunk size 警告不含这些词，不会被误伤。

## 离线外链

`audit_offline_html` 查找：

- 真正的 `<script ... src=` 标签。内联脚本里用来拼 DOM 的模板字符串不算，官方单文件包里就有这种字面量
- `href="http` / `href="https`
- `src="http` / `src="https`
- CSS `url(http` / `url(https`，用来拦住 jsDelivr 上的 IBM Plex 字体
- 内联脚本里的动态外链：`import(` 后面紧跟 http 或 https 字符串。相对路径的动态 import 不算

`xmlns="http://www.w3.org/2000/svg"` 不是网络请求，不在这些规则里。

官方单文件构建默认带这些字体 URL，还会懒加载 mermaid（`import(https://cdn.jsdelivr.net/npm/mermaid@...)`）。编译通道会先用 `neutralize_external_css_urls` 把字体地址换成 `url()`，再用 `neutralize_external_dynamic_imports` 把这一处 mermaid CDN 改写成 `data:` stub（用到 mermaid 视图时抛出「离线未打包 mermaid」），然后审计交付文件。其它未知的 `import(http...)` 和脚本外链清不掉，命令以退出码 1 结束，并且不把 HTML 写到 `--out`。
