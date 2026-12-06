# 5 分钟接入 ArchAtlas

> 目标：在一个真实的 Python / TypeScript / Java 仓库里，从零到「PR 自动跑漂移守卫 + Agent 能查图 + 有一张可点开下钻的活地图」。
> 全程零第三方运行依赖，只需要 [uv](https://docs.astral.sh/uv/)。

ArchAtlas 的核心契约只有一条：**`arch/model.c4` 是设计声明（`declared`），源码里的 import 是代码事实（`observed`），两者不一致就是架构漂移。** 接入就是把这两层建立起来，再让工具持续对账。

## 0. 准备

```bash
# 安装 ArchAtlas（统一 CLI；尚未发布到 PyPI 时从源码装）
uv tool install git+https://github.com/jaredshuai/archatlas@main
uv run archatlas --version    # archatlas 0.2.0
```

> 所有接入命令统一使用 `uv run archatlas ...`。

## 1. 生成候选图（约 1 分钟）

```bash
cd /path/to/your-repo
uv run archatlas init --repo . --out arch/model.c4 --report arch/candidate.json
```

它会：

- 把一级目录识别为候选模块（自动跳过 `tests/` `docs/` `scripts/` `.venv` 等非业务目录）；
- 扫描源码里真实存在的跨模块 import，生成带 `file:line` 证据的关系；
- 把被 ≥60% 业务模块依赖的模块标为 `candidate: shared-foundation`；
- 把拿不准的事列入 `needs_confirmation`：没有跨模块依赖、孤岛模块、模糊边界。

**这一步产出的只是 `candidate`，不是架构。** 文件头部写明 `STATUS: CANDIDATE (generated from observed imports; requires human confirmation)`。默认不会覆盖已有的 `arch/model.c4`——那是防止覆盖人工成果。

## 2. 人工审阅并确认边界（约 3 分钟，最关键）

打开 `arch/model.c4`，逐项核对：

1. **模块划分对不对？** 一级目录 = 模块只是推断。如果 `src/` 下其实有多个业务域，手工拆成多个 `module` 元素并用 `link` 绑定到对应目录。
2. **边是不是都该存在？** 每条关系标题写明证据条数，`link` 指向代表性 `file:line`。看到不认识的依赖，去源码核对——它可能是历史遗留的违规依赖，**这正是 ArchAtlas 要帮你发现的**。
3. **`needs_confirmation` 里的每一项。** 孤岛模块：它真的不依赖任何人，还是通过回调 / 事件总线 / 依赖注入（这些本工具看不见）？公共基础模块：它真的无业务状态吗？

审阅完的 `.c4` 就是你的 `declared` 层。**从这一刻起它是人工确认的（`confirmed`）边界**，后续任何修改都应当是有意识的决策，而不是为了让检查通过。

## 3. 本地验证零漂移（约 30 秒）

```bash
uv run archatlas check --repo . --model arch/model.c4
```

退出码 `0` = 声明与源码一致。如果你在第 2 步删掉了某些候选边（认为它们是违规依赖），这里会报 `undeclared_dependency`——**这是正确的**，说明工具抓到了你认定不该存在的依赖。此时要么修代码，要么承认它存在、把声明加回去。

## 4. 接 CI 门禁（约 1 分钟）

复制模板到你的仓库：

```bash
mkdir -p .github/workflows
cp templates/github-actions/archatlas-drift-gate.yml .github/workflows/
```

按仓库情况改文件顶部两个变量：

```yaml
env:
  ARCHATLAS_REPO: .                 # 源码根目录
  ARCHATLAS_MODEL: arch/model.c4    # 模型文件
```

之后每个 PR 自动：

- **增量对账**（只核验改动涉及的模块，快）→ 有漂移则非 0 退出，**阻断合入**；
- **全量对账**（push 到 `main` 时兜底）；
- **生成 2D 活地图**并作为 artifact 上传，审阅者可直接下载打开。

可选：本地 pre-push 钩子，把拦截提前到推送之前：

```bash
cp templates/hooks/pre-push-drift-check.sh .git/hooks/pre-push && chmod +x .git/hooks/pre-push
```

## 5. 挂载只读 MCP Server 给 Agent（约 1 分钟）

让 Coding Agent 施工前能查图，而不是全仓 grep。Server 本身就是一个命令 `uv run archatlas mcp`（stdio JSON-RPC 2.0）。在 Agent 客户端的 MCP 配置里挂载它：

```json
{
  "mcpServers": {
    "archatlas": {
      "command": "archatlas",
      "args": ["mcp"],
      "cwd": "/path/to/your-repo"
    }
  }
}
```

暴露三个**只读**工具：

| 工具 | 用途 |
|---|---|
| `get_architecture_overview` | 模块列表、边计数、有无漂移 |
| `get_module_context` | 某模块的入边 / 出边，每条带模型行号与 `file:line` |
| `check_drift` | 完整漂移报告 |

然后把 [skills/archatlas/SKILL.md](../skills/archatlas/SKILL.md) 装进 Agent 的 Skill 目录（或直接贴进系统提示）。它规定了 Agent 的四个标准环节和一条铁律：**不得为了让检查通过而擅自改写人工确认的边界。**

## 6. 生成活地图（随时）

```bash
uv run archatlas map --repo . --model arch/model.c4 --out archatlas-map.html
```

单文件、零外链、双击即开。总图看拓扑，点模块下钻内部结构，点连线看 `Declared` / `Observed` 双层证据，漂移边红色高亮。默认 `--renderer legacy`，不依赖 Node。本机有官方 LikeC4 1.61.1 时可以用 `--renderer likec4`；它会拒绝 stderr 假绿，并清掉字体 CSS 里的外链。`--renderer guide` 是同一套官方图加上左图右旁白的薄壳，字体不走外链。`auto` 缺少 CLI 时仍回退 `legacy`。冷启动若要三层控密草稿，给 `init` 加上 `--layered`，同目录会多一份 [guide-manifest.json 契约](../src/archatlas/guide/README.md)。

## 日常：三个习惯

| 时机 | 动作 |
|---|---|
| 改代码前 | MCP `get_module_context` 看影响面 |
| 改代码后 | `uv run archatlas check --changed-since HEAD`；退出码 `2` 就停下交给人 |
| 重构（rename / move / split / merge） | `uv run archatlas migrate --base <旧 ref> --head <新 ref>`，把 `MigrationProposal` 交人确认 |

## 常见问题

**`check` 报了 `undeclared_dependency`，但我就是需要这条依赖。**
这说明你的架构声明与真实意图不一致。两条路：改代码让依赖消失，或者——如果这条依赖是合理的——在 `.c4` 里补声明。**后者是一次架构决策**，应当在 PR 里说明并由维护者批准，而不是 Agent 悄悄改掉。

**`check` 报了 `missing_in_code`。**
模型声明了一条代码里已不存在的依赖。通常是重构后忘了更新模型。确认代码确实不再依赖后，删掉模型里的声明。

**某个模块明明被用了，`init` 却说它是孤岛。**
ArchAtlas 只看 `import` 声明。回调、事件总线、依赖注入、反射、SPI 产生的依赖不可见。手工在 `.c4` 里补上这条关系即可——这正是需要人的地方。

**一级目录和真实边界不一致。**
把 `.c4` 里的 `module` 元素按真实边界重新划分，用 `link` 绑定到目录或文件。`init` 的模块划分只是起点。

**`--out` 写到别处可以吗？**
可以，但 `.c4` 里的 `link` 是相对 `.c4` 所在目录的。推荐放在 `arch/model.c4`，让 `link ../<module>` 能指回源码。放到仓库外时 `init` 会如实报 `self_check=PARSE_ERROR`。

## 参考

- [skills/archatlas/SKILL.md](../skills/archatlas/SKILL.md)：Agent 标准动作与铁律
- [templates/github-actions/archatlas-drift-gate.yml](../templates/github-actions/archatlas-drift-gate.yml)：CI 门禁模板
- [templates/hooks/pre-push-drift-check.sh](../templates/hooks/pre-push-drift-check.sh)：本地钩子
- [GLOSSARY.md](../GLOSSARY.md)：`observed` / `declared` / `inferred` / `confirmed` 与漂移语义
- [docs/adr/0001-evidence-layers-and-mvp-boundary.md](adr/0001-evidence-layers-and-mvp-boundary.md)：证据分层决策记录
