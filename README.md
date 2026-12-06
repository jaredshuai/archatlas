# ArchAtlas

> 面向 AI 编程的、可递归展开的 2D 工程语义地图（CAD 工程图隐喻）。

ArchAtlas 把软件仓库当作需要长期维护的工程图来呈现：总图帮助人和 Agent 快速掌握主要职责与跨模块关系；任意逻辑节点都可以下钻到局部拓扑、源码位置、符号、接口、调用链等可核验的实现证据；每一条关系都能解释"它为什么存在"。

产品愿景、用户故事与验证路线见 [docs/VISION.md](docs/VISION.md)；术语定义见 [GLOSSARY.md](GLOSSARY.md)。

## 核心原则

1. **自由深度，不锁死层级**——包含树的深度随观察范围和问题变化，不强制固定四层，也不把所有工程实体放进统一缩放等级。
2. **顶层关系由底层证据聚合，可溯源**——总图上一条边必须能下钻到它由哪些底层关系聚合而来，直到源码位置、接口或明确的设计声明。
3. **证据严格分层，允许 Unknown**——`observed`、`declared`、`inferred`、`confirmed` 四层互不覆盖；证据不足时合法地显示 `Unknown`、`Candidate`、`Needs Confirmation`，严禁 AI 推断覆盖人工确认。
4. **随代码增量演化，同时服务人与 Agent**——地图随 Git 变更增量更新，未修改的实体保持稳定；同一份模型既投影为人的 2D 地图，也通过稳定接口供 Agent 查询。

## 非目标

- **不做 3D 地图。**
- **不做项目管理看板。** Issue、PR 仅附着于工程实体，不构成地图的主结构。
- **首版不自研编译器、LSP 或图数据库。** 优先复用成熟的索引器、架构模型格式、渲染与布局组件。
- 不把"自动逆向恢复任意仓库的正确架构"当作首版必须解决的问题。

## 当前阶段

ArchAtlas 处于**路线 B 机制验证**阶段：确定性漂移对账（Python / TS / Java）、离线 2D 活地图、只读 MCP 查询、身份迁移提案、候选模型冷启动与 Agent A/B 评测基准都已有可运行实现，但尚未在真实仓库上通过 [Go/No-Go 验收](docs/VISION.md#44-gono-go-验收问题清单)。

当前优先验证**路线 B：声明式活地图 + 确定性漂移核验**——由 Agent 根据代码、文档与人的确认建立并持续维护架构模型，再用少量确定性检查发现"代码变了但模型没有更新"。路线 A（代码优先自动恢复）作为对照。

## 快速上手

需要 [uv](https://docs.astral.sh/uv/)；零第三方运行依赖。

```powershell
# 安装（构建并安装 archatlas 包）
uv sync

# 1. 对账：模型声明 vs 源码事实（退出码 0 无漂移 / 2 有漂移 / 1 出错）
uv run archatlas check --repo examples/mini-shop --model examples/mini-shop/arch/model.c4
uv run archatlas check --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --changed-since HEAD

# 2. 冷启动：从源码 import 事实生成 candidate 草稿（默认不覆盖已有 .c4）
uv run archatlas init --repo examples/mini-shop --out examples/mini-shop/arch/model.c4 --report candidate.json
#    三层控密草稿另加 --layered，会在同目录写出 guide-manifest.json（人话一律 inferred）
uv run archatlas init --repo examples/mini-shop --out examples/mini-shop/arch/model.c4 --layered --force

# 3. 生成离线单文件 2D 活地图（双击即可打开）
#    --renderer 默认 legacy（零 Node 轻量离线 HTML）
#    likec4 = 官方原生单文件 HTML；guide = ReactLikeC4 左图右旁白薄壳；auto 缺少 CLI 时回退 legacy
uv run archatlas map --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --out dist/map.html
uv run archatlas map --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --out dist/map.html --renderer likec4
uv run archatlas map --repo examples/mini-shop --model examples/mini-shop/arch/model.c4 --out dist/guide.html --renderer guide

# 4. 重构后的身份迁移提案（带证据、需人工确认）
uv run archatlas migrate --repo . --base <base-ref> --head <head-ref>

# 5. 只读 MCP Server（stdio JSON-RPC 2.0，供 Agent 查询图谱）
uv run archatlas mcp

# 6. Agent A/B 对照评测基准
uv run archatlas benchmark
```

`uv run archatlas --help` 查看全部子命令；实现位于 `src/archatlas/`，`spikes/*` 保留为向后兼容的 re-export 层。

## 冷启动：从陌生仓库生成候选模型

不需要从零手敲 `.c4`。在既有仓库里运行一条命令，从源码里真实存在的跨模块 `import` 推导一份**候选草稿**，人只需审查、微调、确认边界。

**它是 `candidate`，不是 `confirmed`。** 文件头部显式写明 `STATUS: CANDIDATE (generated from observed imports; requires human confirmation)`；每条关系都来自 `observed` 层的真实 import 并附代表性 `file:line`，但「这些目录就是业务模块边界」只是推断。生成器会把拿不准的地方列入待确认清单：没有跨模块依赖、孤岛模块、疑似公共基础模块（被 ≥60% 业务模块依赖）、非业务目录被跳过。默认拒绝覆盖已存在的 `.c4`，除非显式 `--force`——防止覆盖人工已确认的图纸。

实现见 [src/archatlas/init_gen/](src/archatlas/init_gen/)，兼容入口见 [spikes/init_gen/](spikes/init_gen/)，细节见 [spikes/init_gen/README.md](spikes/init_gen/README.md)。

## 仓库导航

| 路径 | 内容 |
|---|---|
| [src/archatlas/](src/archatlas/) | 统一包：`drift_checker`（对账）、`map_viewer`（活地图）、`guide`（导览契约）、`likec4_gate`（编译门禁）、`atlas_mcp`（MCP）、`identity`（身份迁移）、`benchmark`（A/B 评测）与 [cli.py](src/archatlas/cli.py) |
| `spikes/` | 向后兼容层：`from spikes.X import ...` 与 `python -m spikes.X` 仍可用，新代码请用 `archatlas.*` |
| [GLOSSARY.md](GLOSSARY.md) | 域术语表：证据四层、合法不确定态、核心图模型概念 |
| [docs/VISION.md](docs/VISION.md) | 产品愿景、问题背景、核心用户故事、路线对比与 Go/No-Go 验收问题 |
| [docs/ARTIFACTS.md](docs/ARTIFACTS.md) | 产物登记册：每个产物的状态、权威范围与替代关系 |
| [docs/adr/](docs/adr/) | 架构决策记录（ADR-0001：证据分层与 MVP 边界） |
| [examples/](examples/) | 公开合成夹具：`mini-shop`（Python）、`mini-web`（TypeScript）、`mini-billing`（Java） |
| [docs/agents/](docs/agents/) | Agent 协作规则：[角色职责](docs/agents/roles.md)、[域文档布局](docs/agents/domain.md)、[Issue 跟踪](docs/agents/issue-tracker.md)、[分诊标签](docs/agents/triage-labels.md)、[多 AI 讨论章程](docs/agents/section9-discussion-protocol.md) |
| [docs/ideas/inbox.md](docs/ideas/inbox.md) | 想法池：未立项的探索性构想 |
| [docs/ADOPTION.md](docs/ADOPTION.md) | **5 分钟接入指南**：init 生成候选图 → 人工确认 → CI 门禁 → MCP 挂载 → 活地图 |
| [skills/archatlas/SKILL.md](skills/archatlas/SKILL.md) | Agent Skill：施工前查图、施工后核验、重构出提案、证据分层铁律 |
| [templates/](templates/) | 可复用模板：GitHub Actions 漂移守卫、pre-push 钩子 |
| `docs/experiments/` | 验证实验记录（默认不入公开仓，脱敏后的结论单独发布） |
| [AGENTS.md](AGENTS.md) | Agent 工作入口与工程纪律指针 |
| [CODING_STANDARDS.md](CODING_STANDARDS.md) / [RELEASE.md](RELEASE.md) | 编码规范 / 提交与发版纪律 |
| [scripts/](scripts/) | 本地工具：变更日志生成与检查、报告分层结构检查、公开仓脱敏守卫 |
| [src/archatlas/init_gen/](src/archatlas/init_gen/) | 冷启动：从源码 import 事实生成 `candidate` LikeC4 草稿（需人工确认）；`--layered` 同时写出三层视图和 `guide-manifest.json` |
| [src/archatlas/guide/](src/archatlas/guide/) | 导览契约 `archatlas.guide/0.3`（兼容 0.2）：视图密度、强连通环、高扇入、漂移摘要，以及可选业务流转 `flows` 与局部状态机 `stateMachines` |
| [src/archatlas/likec4_gate/](src/archatlas/likec4_gate/) | LikeC4 1.61.1 硬门禁：stderr 假绿，以及单文件 HTML 的 `url(http` 外链和动态 `import(http`；已知 mermaid CDN 先改写成离线 stub |
| [spikes/init_gen/](spikes/init_gen/) | `archatlas init` 的向后兼容入口；实现不在此复制 |


## 参与方式

- 问题与规格通过 GitHub Issues 管理，使用 `gh` CLI 操作；分诊标签见 [docs/agents/triage-labels.md](docs/agents/triage-labels.md)。
- 命名领域概念时使用 [GLOSSARY.md](GLOSSARY.md) 中的术语；发现术语缺口先在 Issue 中标记。
- 提交遵循 Conventional Commits，发版纪律见 [RELEASE.md](RELEASE.md)。
