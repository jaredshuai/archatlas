<!-- lazypack:start block=artifacts-register src=DECISIONS.md@0.7.0 gen=743fede224a031e1 input=23570a477e1ec2b4 fp=59169a5ea203ceac -->
# 产物登记册 (ARTIFACTS)

> 派生自 lazypack-discipline 固定层 DECISIONS.md@0.7.0（依据 lazypack-setup 内置快照编译，来源内容标识: 6f537b1ef390cbbfa9cea245fc615cb5f727fe2b；离线事实源查阅 lazypack-setup/references/DECISIONS.md）§4。
> 原则：一个东西只有一个家；能推导出来的不手写；有生命周期的写清何时死。

## 1. 产物状态词与流转规则

| 状态词 | 含义 | 流转约束 |
|---|---|---|
| `current` | 当前唯一的现行有效基准 | **在同一主题/用途的权威范围内全局唯一**（不同 feature 规格或多项有效 ADR 可各自主管对应主题的 current）。经明确确认存在替代关系的新产物标为 `current` 时，被替代旧产物方可标记为 `superseded` 并互指；未确认替代关系的不自动假定废弃 |
| `reference` | 外部素材、外部规范、参考设计 | 永久作为参照依据 |
| `exploration` | 探索方案、对比调研 | 仅供比对，不作为实现基准 |
| `superseded` | 已废弃或被取代的旧产物 | 状态变化本身不构成文件移动或删除授权；按材料类型、保留目的、有效引用及四步关卡（确认替代、核查引用、安全封存、登记更新）处理；setup 首期保持原位保留（preserve-existing），不执行自动 `git mv` 物理迁移；登记行同步更新互指新产物 |
| `pipeline` | 由源文件生成的派生品（图标、数据） | 登记源与生成器命令；严禁手工修改派生文件，重新运行 pipeline 生成 |
| `wip` | 正在编写或设计中的未决草案 | 完成后裁决为 `current` 或归档 |

> [!IMPORTANT]
> **未登记产物视为未决**：册上查不到的产物，先向维护者核实，严禁按文件名或创建日期猜测新旧！

## 2. 现存产物登记表

| 产物相对路径 | 类别 | 状态 | 来源/对应票/ADR | 说明 |
|---|---|---|---|---|
| docs/agents/issue-tracker.md | 任务跟踪 | current | Matt Pocock setup | GitHub Issues，经前置核验有效；本目录未绑定 remote |
| CODING_STANDARDS.md | 编码规范 | current | DECISIONS.md@0.7.0 | setup 派生编码标准 |
| RELEASE.md | 发版规范 | current | DECISIONS.md@0.7.0 | 固定纪律已编译；项目打包方案未选定 |
| docs/agents/roles.md | 角色映射 | current | DECISIONS.md@0.7.0 | 已安装证据与调用验证分列；私有原文未绑定 |
<!-- lazypack:end block=artifacts-register -->

## 3. 项目自选材料与存量文档登记（非受管协作区）

> 本区由团队与 Agent 协同维护，位于受管托管区外部。遵循保留既有模式（preserve-existing），登记已存在各逻辑区域的实际原件、探索性想法池、访谈纪要归档或外部参考素材。八大逻辑区域（方向、需求与验收、设计与决策、规则与术语、工作与进度、现状与使用说明、验证与观察、来源材料）为逻辑导航，不强制预建八个物理目录。支持 path#anchor 细粒度定位；setup 重跑保持本区已有手工排版与字节不变：

| 产物相对路径 / 锚点 | 逻辑区域 | 状态 | 维护者 / 更新触发 | 来源 / 替代关系 / 依据说明 |
|---|---|---|---|---|
| docs/agents/domain.md | 规则与术语 | current | 规划者 / 域文档布局或读取规则变化时 | Matt setup 已确认的 single-context 消费规则；原位保留 |
| docs/agents/triage-labels.md | 工作与进度 | current | 维护者 / tracker 标签映射变化时 | Matt setup 已确认的五个 triage 标签；原位保留 |
| docs/agents/section9-discussion-protocol.md | 规则与术语 | reference | 维护者 / 上游规程更新时 | 随包原样复制；与固定层差异按 roles.md 项目层说明处理 |
| docs/ideas/inbox.md | 来源材料 | exploration | 规划者 / 未立项构想产生或流转时 | 本次经确认启用的非受管想法池种子，不是已批准任务 |
| docs/interviews/README.md | 来源材料 | reference | 规划者 / 真实研讨纪要入档时 | 纪要检索入口；不自动批准全部子文件，本次无实际纪要 |
| scripts/changelog.mjs | 现状与使用说明 | current | 维护者 / 明确批准更新本地工具时 | 随包非受管副本；手动 init/check/release，未接 Hook 或 CI |
| scripts/check_report_layers.mjs | 验证与观察 | current | 执行者与审查者 / 实施票交付报告核验时 | 随包非受管结构检查器；复制不代表报告已核验或业务验收通过 |
| CHANGELOG.md | 现状与使用说明 | pipeline | 书记员 / 发版时由提交生成版本区段 | 由 node scripts/changelog.mjs init 播种；本次仅 Unreleased 骨架，无版本区段 |
| vault:raw-qa | 来源材料 | reference | 维护者 / 私有仓权限或归档目标变化时 | 私有来源仓的安全别名；公开仓只记别名，不记仓库地址与提交号。2026-10-12 已创建、克隆并上传首批材料；远程 PRIVATE 已核验；实际写入仍按 session-authorized 逐会话授权 |
| vault:raw-qa#2026-10-11 | 来源材料 | reference | 规划者与维护者 / 核验历史来源或获授权补充材料时 | 2026-10-11 对话导出与交接两份原件；2026-10-12 归档，远程 SHA-256 与来源一致；部分引用正文、独立附件缺失，详见批次 README 与 manifest.json；不是现行规格 |
| README.md | 现状与使用说明 | current | 维护者 / 定位、原则、非目标或仓库结构变化时 | 仓库入口：一句话定位、四大核心原则、非目标、当前阶段与目录导航；详情分别以 GLOSSARY.md 与 docs/VISION.md 为准 |
| docs/VISION.md | 方向 | current | 规划者与维护者 / 愿景、用户故事或路线选择变化时 | 产品愿景、问题背景、6 条核心用户故事、路线 A/B 对比与 Go/No-Go 验收问题清单；提炼自 vault:raw-qa#2026-10-11，该来源仅为参考不是现行规格；路线切换须经对照实验结论支持 |
| GLOSSARY.md | 规则与术语 | current | 维护者 / 新增或修改域术语定义时 | 共享领域词汇表（遵循 docs/agents/domain.md）：证据四层与红线、合法不确定态、核心图模型概念、路线术语；Issue 与提案中的概念命名以此为准 |
| src/archatlas/drift_checker/ | 验证与观察 | exploration | 执行者 / 对账规则、增量语义或 LikeC4 语法子集变化时 | 路线 B 机制 Spike：LikeC4 模型声明的跨模块关系 × 源码 import 的确定性对账器（observed / declared / Architecture Drift 按 GLOSSARY.md）；Python 用 AST，TS/JS 用词法级扫描，支持基于 git 变更集的增量对账；合成夹具上的可行性验证，不是真实仓库验收，不作为实现基准；运行与边界见 src/archatlas/drift_checker/README.md |
| src/archatlas/drift_checker/README.md | 现状与使用说明 | exploration | 执行者 / 运行命令、对账规则或设计边界变化时 | Spike 的运行命令、对账规则、全量与增量语义、退出码、实测输出与设计边界（静态 import 事实层，非运行时追踪）；含与 ADR-0001 §3.4 的关系说明及实测得到的 LikeC4 1.61.1 语法事实 |
| examples/mini-shop/ | 验证与观察 | reference | 执行者 / 夹具模块或 import 关系变化时 | 公开合成的多模块电商夹具（5 个模块、18 个 Python 文件，可运行），作为 Python 对账基线；改动须同步 examples/mini-shop/arch/model.c4、tests/test_drift_checker.py 与 tests/test_mutations.py |
| examples/mini-shop/arch/model.c4 | 设计与决策 | exploration | 执行者 / 夹具结构或允许依赖变化时 | 夹具的 LikeC4 架构模型：全部自定义元素、任意嵌套；1 个全局视图 + 2 个钻取视图；已用 LikeC4 1.61.1 的 `likec4 validate` 校验通过 |
| examples/mini-web/ | 验证与观察 | reference | 执行者 / 夹具模块或 import 关系变化时 | 公开合成的 TypeScript 多模块夹具（4 个模块、15 个 .ts 文件），作为 TS 对账基线；改动须同步 examples/mini-web/arch/model.c4、tests/test_js_imports.py 与 tests/test_mutations.py |
| examples/mini-web/arch/model.c4 | 设计与决策 | exploration | 执行者 / 夹具结构或允许依赖变化时 | 夹具的 LikeC4 架构模型：全部自定义元素；1 个全局视图 + 2 个钻取视图；已用 LikeC4 1.61.1 的 `likec4 validate` 校验通过 |
| tests/test_drift_checker.py | 验证与观察 | current | 执行者 / 对账器行为或 mini-shop 夹具变化时 | drift_checker 的基础测试（15 个用例）：Python 基线一致、只改代码、只删代码、模块内不误报、夹具端到端可运行及失败路径 |
| tests/test_js_imports.py | 验证与观察 | current | 执行者 / TS/JS 提取器或 mini-web 夹具变化时 | TS/JS 依赖提取的单元测试（75 个用例）：语句写法、假阳性过滤、说明符解析、失步报错与 mini-web 基线 |
| tests/test_mutations.py | 验证与观察 | current | 执行者 / 对账规则、增量语义或任一夹具变化时 | 临时 git 仓库里的受控变更测试（Python / TS / Java 三夹具参数化）：11 类演进场景在各夹具上验证，全量与增量结论一致、无假绿；含「删除整个模块不得假绿」与 Python 命名空间包增量回退的回归用例；Java 夹具的跨模块移动场景因每条边有多条证据而不适用，显式 skip |
| pyproject.toml | 现状与使用说明 | current | 维护者 / Python 版本、依赖或构建配置变化时 | uv 项目定义：可安装包 `archatlas` v0.2.0（hatchling 构建，`[project.scripts] archatlas = "archatlas.cli:main"`，`[tool.uv] package = true`），零第三方运行依赖，dev 组仅 pytest；pytest 配置 `pythonpath = ["."]` 让兼容层可导入；锁文件 uv.lock 由 `uv lock` 生成，不手改；wheel 排除 guide_shell 的 node_modules |
| docs/adr/0001-evidence-layers-and-mvp-boundary.md | 设计与决策 | current | 规划者与维护者 / 证据分层、非目标或首阶段验证路线变更时 | ADR-0001：正式固化证据四层与红线、合法不确定态、非目标（不做 3D/不锁死固定层级/不做看板）与路线 B 优先及 Q5 反向漂移验证门槛；与 GLOSSARY.md、docs/VISION.md 对齐 |
| .github/workflows/ci.yml | 验证与观察 | current | 维护者 / 门禁步骤、Python 版本或触发条件变化时 | GitHub Actions 持续验证门禁：push 到 main 与所有 pull_request 触发，使用 `uv sync --locked` 依次运行 pytest、基线漂移自检（mini-shop、mini-web 与 mini-billing 零漂移）与公开仓脱敏守卫；任一失败标记检查失败（配合分支保护可阻止合并） |
| scripts/check_public_leaks.py | 验证与观察 | current | 维护者 / 脱敏规则或忽略扩展名变化时 | 公开仓脱敏守卫：使用通用正则扫描 git 跟踪文本文件（含 `.lock`），检测 RFC1918 私网 IP、GitHub/AWS/OpenAI/Slack 凭据、PEM 私钥与 `*-vault` URL；不回显敏感原文，读取异常 fail-closed |
| tests/test_public_leaks.py | 验证与观察 | current | 执行者 / 脱敏守卫规则变化时 | 脱敏守卫的自动化测试（5 个用例）：真实仓零命中且覆盖 `uv.lock`、全部合成探针命中且不回显原文、`.lock` 检出、非 UTF-8 文本不跳过、读取错误 fail-closed |
| src/archatlas/atlas_mcp/ | 验证与观察 | exploration | 执行者 / 工具 schema、分帧方式或只读边界变化时 | 最小只读 MCP Server Spike：把 spikes/drift_checker 封装为 stdio JSON-RPC 2.0 的 3 个只读工具（get_architecture_overview / get_module_context / check_drift），纯标准库实现；为 Agent A/B 对照实验准备查询接口，不是实现基准；运行、入参出参见 src/archatlas/atlas_mcp/README.md |
| tests/test_atlas_mcp.py | 验证与观察 | current | 执行者 / MCP 工具行为或协议面变化时 | MCP Server 的自动化测试（22 个用例）：initialize 与 tools/list 的 schema、三个工具在夹具与注入漂移副本上的语义、协议与参数校验、路径安全边界、子进程 stdio 真实链路（含多字节 Content-Length 与按行 JSON 混用）、只读保证；入口 `uv run pytest -v` |
| src/archatlas/map_viewer/ | 验证与观察 | exploration | 执行者 / 布局、交互或证据分层样式变化时 | 2D 活地图生成器 Spike：把 drift_checker 对账结果与 LikeC4 嵌套层级渲染为离线单文件 HTML（纯 HTML/CSS/SVG/原生 JS，零外链）；总图分层有向布局、模块下钻保留外部上下文、连线按 matched / undeclared_dependency / missing_in_code 与模块内 intra 严格分层高亮、点击直溯 file:line；生成物写入 /dist/（已 gitignore），不是实现基准；运行与交互见 src/archatlas/map_viewer/README.md |
| tests/test_map_viewer.py | 验证与观察 | current | 执行者 / 生成器输出结构或渲染逻辑变化时 | 活地图生成器的自动化测试（7 个用例）：Python/TS 基线生成与零外链校验、模块与子元素 description 真实断言、箭头 CSS 与模块内 intra 分层、注入违规与删边、参数/源码错误退出码 1、占位符安全；入口 `uv run pytest -v` |
| src/archatlas/guide/ | 设计与决策 | current | 执行者 / 导览契约、密度上限、诊断口径或行为视图变化时 | `guide-manifest.json`（schemaVersion `archatlas.guide/0.3`，兼容 `0.2`）与三层投影：L0 总览、L1 每模块最多 8 节点且无 detail 边、L1 去掉邻居之间的边、视图带 nodeIds；specification 用 size/textSize 拉开总览字号；L2 子包与工程体检；机器人话只标 inferred；环、高扇入和漂移写在 diagnostics；可选 `flows`（业务流转 + 泳道 + 步骤）与 `stateMachines`（挂模块的局部状态机），引用缺失报硬漂移，静态依赖核对写 `observedMatch`；说明见 src/archatlas/guide/README.md |
| src/archatlas/guide_shell/ | 验证与观察 | current | 执行者 / 薄导览壳交互或离线字体约束变化时 | `archatlas map --renderer guide` 的 Vite 薄壳：官方 ReactLikeC4、`injectFontCss={false}`、左图右旁白、人话/体检开关、业务流转双态（拓扑步进 ↔ 时序泳道，纯本地 SVG）与模块下钻的局部状态机挂件；node_modules 不入库；说明见 src/archatlas/guide_shell/README.md |
| src/archatlas/likec4_gate/ | 验证与观察 | current | 执行者 / LikeC4 假绿规则或离线外链规则变化时 | 官方 LikeC4 1.61.1 的两道硬门禁：validate/build 必须扫描 stderr 里的嵌套 actor、Invalid、Could not resolve 等假绿文本；单文件 HTML 还要审计 script src、href/src 的 http、CSS url(http) 和动态 import(http)；已知 mermaid CDN 动态 import 先改写成 data: stub 再审计；说明见 src/archatlas/likec4_gate/README.md |
| tests/test_guide_contract.py | 验证与观察 | current | 执行者 / 导览契约或分层生成器变化时 | 契约与密度检查的自动化测试：mini-shop `--layered` 零漂移、上帝模块、L0/L1 预算、谓词半展开、SCC 与 forbid 指令；不写入 confirmed |
| tests/test_behavior.py | 验证与观察 | current | 执行者 / 业务流转、状态机或行为核对变化时 | 业务流转与状态机的自动化测试：0.2 可选兼容、字段/枚举/id 重复与悬空状态拒绝、模型扫描、`matched` / `conceptual_only` / `missing_in_model` 三态、挂载点与视图核对、`enrich_manifest` 不改原文档、作者段落保留与 `confirmed` 拒绝、`guide-check` 与统一 CLI 退出码 |
| tests/test_likec4_gate.py | 验证与观察 | current | 执行者 / 假绿扫描或离线审计变化时 | 门禁单测：嵌套 actor 在 exit 0 且 JSON valid=true 时仍失败、chunk 警告放行、jsDelivr 字体 URL 被命中并在交付前清掉、mermaid CDN 动态 import 改写成 data: stub、其它 import(http 仍拦截、legacy HTML 仍通过审计；编译器用注入 runner |
| tests/test_map_renderer.py | 验证与观察 | current | 执行者 / map --renderer 选择策略变化时 | renderer 策略：默认 legacy、auto 缺少 CLI 时回退且不选 guide、显式 likec4 或 guide 缺失或门禁失败时退出码 1 |
| examples/mini-billing/ | 验证与观察 | reference | 执行者 / 夹具模块或 import 关系变化时 | 公开合成的 Java 多模块结算夹具（4 个模块 billing / invoice / ledger / shared，13 个 .java 文件），作为 Java 事实层的对账基线；刻意保留禁止依赖（ledger 不依赖 invoice）；Statement.java 自带注释 / 字符串 / 文本块假 import 陷阱；改动须同步 arch/model.c4 与 tests/test_java_imports.py |
| examples/mini-billing/arch/model.c4 | 设计与决策 | exploration | 执行者 / 夹具结构或允许依赖变化时 | 夹具的 LikeC4 架构模型：全部自定义元素；1 个全局视图 + 2 个钻取视图；declared 5 条跨模块依赖与 observed 一一对应 |
| src/archatlas/drift_checker/java_imports.py | 验证与观察 | current | 执行者 / Java 词法规则或模块映射变化时 | Java 静态依赖提取器：词法级剥离注释 / 字符串 / 文本块 / 字符字面量后识别 package、import、static import、通配 import；import 首段映射为一级模块，标准库与三方包自然排除；未闭合构造直接报错；已知盲点：全限定名引用与反射 / SPI 依赖不可见 |
| tests/test_java_imports.py | 验证与观察 | current | 执行者 / Java 提取器或 mini-billing 夹具变化时 | Java 依赖提取的自动化测试（28 个用例）：四种 import 写法、注释 / 字符串 / 文本块假阳性、package 提取、模块映射边界、行号在块注释与文本块后不偏移、CRLF、Java 与 TS 并存、未闭合构造与非 UTF-8 报错、夹具基线零漂移、注入 ledger→invoice 违规（全量与 --changed-files 增量）、删除 ledger→shared、同模块重命名与改实现不误报 |
| src/archatlas/identity/ | 验证与观察 | exploration | 执行者 / 相似度权重、推导阈值或快照信号变化时 | 身份连续性与迁移提案引擎 Spike（回答 VISION Q7）：从 git 提交树读取模块快照（文件 / 顶层符号 / 对外依赖，observed），用 git -M 重命名、路径 Jaccard、符号 Jaccard 三路信号合成相似度，推导 rename / move / split / merge / ambiguous / new_candidate 六类 inferred 提案；所有提案 status 恒为 requires_confirmation，不提供任何写 confirmed 的接口；粒度为一级目录，TS / Java 符号为词法识别；算法边界见 src/archatlas/identity/README.md |
| tests/test_identity_migration.py | 验证与观察 | current | 执行者 / 提案推导规则或快照信号变化时 | 身份迁移引擎的受控重构测试（10 个用例）：在临时 git 仓库里真实构造两个提交，覆盖整模块重命名、拆分、合并、只改函数体零提案、全新模块不绑旧身份、弱相似 ambiguous、模块内文件移动身份不变、Markdown 输出与失败路径；全部断言 requires_confirmation |
| src/archatlas/benchmark/ | 验证与观察 | exploration | 执行者 / 任务集、策略实现或指标口径变化时 | Agent A/B 对照评测基准 Spike（回答 VISION Q8）：6 类架构理解任务 × 2 个公开夹具，A 组裸扫描（遍历源码正则搜索）vs B 组 Atlas 只读查询（经 MCP 协议层），输出准确率 / 读取文件数 / 字符量 / 调用次数的 Markdown 与 JSON 对比；离线确定性模拟、无 LLM；B 组准确以地图已建好为前提，建图成本不计入；A 组在 undeclared 任务上靠列全部边"答对"、在 missing 任务上必然失败，均如实记录；边界见 src/archatlas/benchmark/README.md |
| tests/test_benchmark.py | 验证与观察 | current | 执行者 / 评测任务、策略或汇总口径变化时 | 评测基准的自动化测试（11 个用例）：12 个任务两组零崩溃、B 组漂移检出准确率 100%、B 组读取量不到 A 组一半、逐任务指标能加总成汇总、A 组 missing 必然失败且如实记录、Markdown 必含诚实边界声明、CLI 两种格式退出码 0、只用仓内公开夹具 |
| skills/archatlas/SKILL.md | 规则与术语 | current | 维护者 / Agent 标准动作、MCP 工具面或证据分层红线变化时 | 跨仓库接入的标准 Agent Skill（frontmatter name/description 齐全）：规定四个环节——施工前用 MCP get_architecture_overview / get_module_context 摸清边界与影响面、施工后 archatlas check（优先 --changed-since）、重构时 archatlas migrate 生成 MigrationProposal 交人确认、交付时如实汇报退出码与漂移；证据分层铁律：不得为了凑绿灯改写 confirmed 边界，undeclared_dependency / missing_in_code 必须原样暴露给人；含统一 CLI 与 python -m 等价入口对照 |
| templates/github-actions/archatlas-drift-gate.yml | 验证与观察 | current | 维护者 / CI 步骤、安装方式或阻断逻辑变化时 | 可复用 GitHub Actions 漂移守卫模板：PR 增量对账（--changed-since base.sha）、push 到 main 全量；漂移以非 0 退出阻断合入并输出解释；always() 生成 2D 活地图并以 artifact 上传；仓库路径经 ARCHATLAS_REPO / ARCHATLAS_MODEL 环境变量配置；不吞退出码（无 \|\| true） |
| templates/hooks/pre-push-drift-check.sh | 验证与观察 | current | 维护者 / 钩子逻辑或安装方式变化时 | 可复用 pre-push 钩子：从 stdin 读取推送 ref，远端分支存在时增量对账、首次推送退回全量；缺少 archatlas 命令或模型文件时跳过而非崩溃；通过 bash -n 语法校验 |
| docs/ADOPTION.md | 现状与使用说明 | current | 维护者 / 接入步骤、命令或模板变化时 | 5 分钟接入指南：安装 → init 生成 candidate 图 → 人工审阅确认边界（最关键）→ check 零漂移 → 复制 CI 模板并配置路径 → 挂载只读 MCP → 生成活地图；含日常三个习惯与常见问题（补声明是架构决策须批准、missing_in_code 处理、孤岛模块成因、link 相对路径）；引用的全部模板与命令路径经测试校验存在 |
| tests/test_adoption_kit.py | 验证与观察 | current | 执行者 / 接入套件任一文件变化时 | 接入套件的结构化校验（14 个用例）：SKILL frontmatter 完整、四环节与 MCP 工具引用、证据分层铁律表述、命令对照与现有入口一致；CI 模板结构（步骤、增量 / 全量、artifact、不吞退出码、2 空格缩进无 tab）；钩子 bash -n 与 stdin / 回退逻辑；ADOPTION 引用路径全部存在、五个命令齐全、candidate 边界与「补声明须批准」表述；四文件脱敏 |
