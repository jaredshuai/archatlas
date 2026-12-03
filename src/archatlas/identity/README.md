# identity：身份连续性与迁移提案引擎（Spike）

> 状态：`exploration`（登记于 [docs/ARTIFACTS.md](../../../docs/ARTIFACTS.md) §3）。一次性验证代码，不是实现基准。
> 术语按 [GLOSSARY.md](../../../GLOSSARY.md)：`Canonical Entity`、`Identity Continuity`、`observed`、`inferred`、`confirmed`。

回答 [VISION §4.4](../../../docs/VISION.md#44-gono-go-验收问题清单) 的 **Q7**：重命名、移动、拆分、合并后，逻辑实体身份是否连续？

本 Spike 的答案不是"自动识别身份"，而是：**用确定性结构信号生成带证据、带相似度的 `inferred` 提案，交由人确认**。它刻意不做的事比做的事更重要——绝不静默删除再新建，绝不猜测继承关系，绝不让推断结果冒充 `confirmed`。

## 1. 运行

```powershell
# 对比两个 git ref（分支 / 标签 / SHA），输出 Markdown
uv run python -m spikes.identity --repo . --base <base-ref> --head <head-ref>

# 结构化输出
uv run python -m spikes.identity --repo . --base <base-ref> --head <head-ref> --format json

# 自动化测试（10 个用例，每个都在临时 git 仓库里真实构造两个提交）
uv run pytest tests/test_identity_migration.py -v
```

退出码：`0` 分析完成；`1` git 命令失败、ref 无法解析或参数错误（stderr 以 `error:` 开头）。

**不依赖工作区状态**：快照直接从 git 对象树读取（`git ls-tree` + `git show`），所以工作区有未提交改动、甚至两个 ref 都不在当前分支上，都不影响结论。

## 2. 证据分层：什么算事实，什么算提案

| 产物 | 层级 | 性质 |
|---|---|---|
| `ModuleSnapshot`（文件集合、顶层符号、对外依赖） | `observed` | 从 git 提交树确定性提取，可复核 |
| `git diff -M` 的重命名判定 | `observed` | Git 的内容相似度猜测；是事实，但**不是身份** |
| `Similarity`（三路重叠度、综合分） | `observed` | 确定性算术，输入相同输出相同 |
| `MigrationProposal` | `inferred` | 由上述事实**推导**，`status` 恒为 `requires_confirmation` |

红线（对齐 [ADR-0001 §2.1](../../../docs/adr/0001-evidence-layers-and-mvp-boundary.md)）：

1. 本引擎**不写任何 `confirmed`**。提案的 `status` 只有一个取值，没有 `confirm()` 之类的接口；确认动作由人在地图维护流程中完成，不在本 Spike 范围内。
2. 提案只陈述结构信号与相似度，**不宣称**"A 就是 B"。相似度 1.0 也只是"值得人看一眼"。
3. Git 的 rename 检测只是三路信号之一，权重最低。GLOSSARY 明确：身份不等于 Git 的 rename 检测结果。

## 3. 算法

### 3.1 快照

对每个一级目录（= 模块）提取三样东西：

- **文件相对路径**（不含模块名前缀）：`gateway.py`、`reconciliation.py`；
- **顶层符号**：Python 用 `ast` 取 `class` / `def`；TS / Java 用词法正则取 `class` / `interface` / `function` / `enum` / `record`；
- **对外依赖**：import 到的其他一级模块名（标准库与三方包因首段不是模块名而自然排除）。

### 3.2 相似度

只在「base 有、head 没有」（`removed`）与「head 有、base 没有」（`added`）的模块之间配对；两侧都在的模块身份默认延续（地址没变）。

```text
score = 0.35 × 文件路径 Jaccard + 0.45 × 顶层符号 Jaccard + 0.20 × git 重命名比例
```

符号权重最高，因为文件改名不影响符号，而符号才是语义；路径次之；git 重命名最低，因为它只是辅助猜测。

### 3.3 推导顺序

| 步骤 | 条件 | 产出 |
|---|---|---|
| 0 多对一识别 | ≥ 2 个 removed 模块对同一个 added 模块的符号重叠 ≥ 20% | 该 added 模块保留给合并阶段，不被 1→1 独占 |
| 1 一对一 | 最高分配对 `score ≥ 0.6` 且有符号或路径重叠 | `rename`（名字变了）或 `move`（名字没变） |
| 2 一对多 | 一个 removed 模块对 ≥ 2 个 added 模块的符号重叠各 ≥ 20% | `split`，逐个列出每个目标的相似度与共有符号 |
| 3 多对一 | ≥ 2 个 removed 模块对同一个 added 模块符号重叠各 ≥ 20% | `merge` |
| 4 弱匹配 | 剩余 removed 模块与某个 added 模块符号重叠 ≥ 20% 但综合分 < 0.6 | `ambiguous`，附候选目标 |
| 5 无匹配 | 剩余 removed 模块没有任何 added 模块与之共享符号 | `ambiguous`，无候选目标，提示"可能是删除或彻底重写" |
| 6 新模块 | 剩余 added 模块 | `new_candidate`，不绑定任何旧身份 |
| 7 模块内移动 | 两侧都在的模块内有 git 判定的文件移动 | `move`，明确写"身份不变，不需要迁移" |

阈值是确定性常量（[engine.py](engine.py) 顶部），没有 LLM 参与，输入相同则输出相同。

## 4. 五个受控场景的结论

全部由 [tests/test_identity_migration.py](../../../tests/test_identity_migration.py) 固化，每个场景在临时 git 仓库里真实构造两个提交：

| 场景 | 结论 | 关键断言 |
|---|---|---|
| 整模块 `git mv` 重命名 | `rename`，git 重命名比例 1.0、符号重叠 1.0 | 证据同时含 `git_rename` 与 `symbol` |
| 单模块拆成两个 | `split`，两个目标各有符号证据；任一目标单独都不到 0.6 | 不误判为 `rename` 或 `new_candidate` |
| 两个模块合并为一个 | `merge`，两个来源各有符号证据 | 不误判为 `ambiguous` |
| 只改函数体 | **零提案** | removed / added 均为空 |
| 全新无关模块 | `new_candidate`，不绑旧身份 | 同时消失的模块报 `ambiguous` 而非被绑成 rename |

另加两个边界：弱相似（共享 2 个符号但综合分 < 0.6）→ `ambiguous`；模块内文件移动 → `move` 且 reason 写明身份不变。

## 5. 设计边界

1. **粒度是一级目录 = 模块**。子目录级、文件级的身份迁移不在范围内；模块内文件移动只报告地址变化。
2. **符号只取顶层定义**。嵌套类、方法、重载不参与相似度；两个模块有同名顶层符号就会被视为"共享"，这是刻意的粗粒度。
3. **TS / Java 符号是词法识别**，不是解析器：`export default class X`、`abstract class Y` 能识别，`const Z = class {}`、`export const fn = () =>` 不能。
4. **依赖信号目前只用于证据展示，不参与评分**。两个模块即使依赖签名完全一致，符号和路径不重叠也不会被配对。
5. **"删掉重建"场景的天然上限**：若 head 侧文件路径完全不同且 git 无法判定重命名，score 只剩 0.45 × 符号重叠，最高 0.45 < 0.6，永远到不了 `rename` 阈值。这类场景会正确落到 `split` / `merge`（看多对一 / 一对多）或 `ambiguous`（一对一），不会误判为 `rename`。
6. **没有做的事**：不处理模块的部分重写（一半符号保留、一半新增）；不区分"拆分后原模块仍存在"（那时原模块是 persisted，新增部分会被报成 `new_candidate`）；不写任何文件；不与 `drift_checker` 的 declared 模型联动——那是下一步。

## 6. 文件

| 路径 | 作用 |
|---|---|
| [model.py](model.py) | `ModuleSnapshot` / `Similarity` / `MigrationProposal` / `Evidence` 数据模型 |
| [snapshot.py](snapshot.py) | 从 git 树读取快照：文件、顶层符号、对外依赖、`-M` 重命名对 |
| [engine.py](engine.py) | 相似度合成与七步推导 |
| [cli.py](cli.py) | 参数、退出码、Markdown / JSON 渲染 |
| [../../tests/test_identity_migration.py](../../../tests/test_identity_migration.py) | 10 个用例：五类受控重构 + 弱相似 + 模块内移动 + 输出格式 + 失败路径 |
