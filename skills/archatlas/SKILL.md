---
name: archatlas
description: 在接入了 ArchAtlas 的仓库里施工时使用：动代码前先用 MCP 查架构图摸清模块边界与影响面，改完用 `uv run archatlas check` 核验漂移，重构时用 `uv run archatlas migrate` 生成迁移提案。严禁为了凑绿灯擅自改写已人工确认的架构边界。触发词：ArchAtlas、架构地图、漂移、drift、模块边界、影响面、迁移提案。
---

# ArchAtlas：施工前查图 → 施工后核验 → 重构出提案

ArchAtlas 把仓库当作一张**工程语义地图**：模块是实体，跨模块依赖是带 `file:line` 证据的边，`.c4` 模型文件是设计声明（`declared`），源码里的 import 是代码事实（`observed`）。两者不一致就是 **架构漂移**。

本 Skill 规定 Agent 在接入了 ArchAtlas 的仓库里的标准动作。前提：仓库根目录有 `arch/model.c4`，且可执行 `uv run archatlas`。

## 证据分层铁律（先读这一段）

| 层级 | 来源 | Agent 能做什么 |
|---|---|---|
| `observed` | 源码 import、Git | 只能由确定性工具产生，Agent 不得手写 |
| `declared` | `arch/model.c4` | Agent 可按人批准的方案修改，不得自行"修正为与代码一致" |
| `inferred` | `uv run archatlas init` / `uv run archatlas migrate` 的候选与提案 | 只能作为提案，**永远不等于事实** |
| `confirmed` | 人工确认 | **Agent 绝不写入、绝不覆盖、绝不删除** |

**铁律**：发现 `undeclared_dependency`（代码有、图没有）时，**不得**为了让 `check` 变绿而直接在 `.c4` 里补一条声明。那等于把违规合法化。正确做法是把漂移原样暴露给人，由人决定：改代码（撤掉越界依赖）**或** 批准后在模型里补声明。`missing_in_code` 同理：不得为了让图"看起来完整"而删掉模型里过时的声明。

## 四个标准环节

### 1. 施工前：先查图，不要盲扫

接到任务后，**先**通过 MCP 摸清边界，而不是一上来全仓 grep：

- `get_architecture_overview` → 有哪些模块、多少条边、当前有没有漂移；
- `get_module_context(module=<你准备改的模块>)` → 它依赖谁、谁依赖它，每条边带 `declared` 模型行号与 `observed` `file:line`。

据此回答：我要改的文件属于哪个模块？这次改动会不会碰到跨模块边？改动会波及哪些下游？

**例外**：仓库没有 `arch/model.c4`，或人明确说"还没接入"——此时不要臆造边界，按普通方式工作，并在交付时提醒可以运行 `uv run archatlas init` 生成候选图。

### 2. 施工后：核验漂移，优先增量

改完代码、提交之前：

```bash
uv run archatlas check --repo . --model arch/model.c4 --changed-since HEAD   # 只核验改动涉及的模块，快
uv run archatlas check --repo . --model arch/model.c4                       # 全量，提交前兜底
```

退出码：`0` 无漂移；`2` 发现漂移（**必须停下来交给人**）；`1` 工具出错（参数、模型语法、源码解析）。

- `0` → 可以继续。
- `2` → 把报告里的 `undeclared_dependency` / `missing_in_code` 连同 `file:line` 原样汇报给人，**不要自行修复模型**。说明你的改动是否有意引入这条依赖。
- `1` → 如实报告工具错误，不要声称"已核验"。

### 3. 重构时：rename / move / split / merge 出迁移提案

当你的改动涉及目录重命名、模块迁移、拆分或合并，**模块身份可能已经变化**。此时：

```bash
uv run archatlas migrate --repo . --base <重构前的 ref> --head <重构后的 ref>
```

它会输出 `MigrationProposal`（`rename` / `move` / `split` / `merge` / `ambiguous` / `new_candidate`），每条带相似度分解与证据，`status` 恒为 `requires_confirmation`。

- 把提案**原样交给人确认**，说明你建议的身份迁移关系；
- `ambiguous` 表示证据不足：**不要替人选一个**，把候选列出来；
- 人确认之前，**不要**据此修改 `.c4` 的模块归属。

### 4. 交付时：如实汇报

交付说明里必须包含：

- 是否运行了 `check`，退出码是什么；
- 若有漂移：哪条边、哪个 `file:line`、你的判断（有意 / 无意 / 不确定）；
- 若涉及重构：是否生成了 `migrate` 提案，提案类型与待确认项。

## 命令对照

统一 CLI（`uv run archatlas`，唯一推荐入口）：

| 用途 | 统一 CLI |
|---|---|
| 对账 | `uv run archatlas check --repo <dir> --model <f.c4> [--changed-since <ref> \| --changed-files ...]` |
| 活地图 | `uv run archatlas map --repo <dir> --model <f.c4> --out <f.html> [--renderer auto\|likec4\|legacy\|guide]` |
| 迁移提案 | `uv run archatlas migrate --repo <dir> --base <ref> --head <ref>` |
| MCP Server | `uv run archatlas mcp` |
| 冷启动 | `uv run archatlas init --repo <dir> --out <dir>/arch/model.c4 [--layered]` |
## 边界

- ArchAtlas 只看 `import` 声明：回调、事件总线、依赖注入、反射产生的依赖**不可见**。`check` 返回 `0` 不代表没有隐藏耦合，只代表"没有观测到未声明的 import"。
- 模块 = 一级目录。真实的业务边界与目录不一致时，以 `.c4` 里 `link` 绑定为准；但改绑定属于改 `declared`，需要人批准。
- 本 Skill 不替代代码审查，只替代"为了理解结构而全仓 grep"。
