# init_gen：候选 LikeC4 模型草稿生成器（Spike）

> 状态：`exploration`（登记于 [docs/ARTIFACTS.md](../../docs/ARTIFACTS.md) §3）。一次性验证代码，不是实现基准。
> 术语按 [GLOSSARY.md](../../GLOSSARY.md)：`observed`、`declared`、`Candidate`、`Needs Confirmation`。

解决真实项目接入 ArchAtlas 的**冷启动痛点**：在陌生或既有仓库里运行一条命令，从源码里真实存在的跨模块 `import` 推导一份候选 `.c4`，人只需审查、微调、确认边界，不必从零手敲。

## 1. 运行

```powershell
# 生成候选草稿；--out 建议放在 <repo>/arch/ 下，link 相对路径以此为准
uv run python -m spikes.init_gen --repo examples/mini-shop --out examples/mini-shop/arch/model.c4 --report candidate.json

# 立刻对账：草稿必须零漂移（退出码 0）
uv run python -m spikes.drift_checker --repo examples/mini-shop --model examples/mini-shop/arch/model.c4

# 自动化测试（16 个用例）
uv run pytest tests/test_init_generator.py -v
```

统一 CLI（`archatlas init`）在 PR #10 合入后接入；本 Spike 已按同名子命令的参数设计，接入时只需转发。

退出码：`0` 生成完成；`1` 参数错误、`--repo` 不存在、`--out` 或 guide 已存在且未传 `--force`、写入失败、分层谓词门禁失败，或 L1 视图超过 8 节点 / 8 边。L0 超预算仍写出文件，并在 stderr 打出 `needs_confirmation`。

| 参数 | 说明 |
|---|---|
| `--repo` | 源码根目录；一级业务目录 = 候选模块 |
| `--out` | 输出的 `.c4`；默认拒绝覆盖已存在文件。与 `--repo` 不在同一盘符时，`link` 写成 `file:///` URI，避免 LikeC4 把裸盘符路径报成 `Expecting URI_WITH_SCHEMA` |
| `--report` | 可选：伴随的 `candidate.json` 候选清单 |
| `--force` | 显式允许覆盖 `--out` |
| `--app-name` | LikeC4 中 `application` 元素名，默认 `application` |
| `--layered` | 生成 L0/L1/L2 三层控密视图，并在 `--out` 同目录写出 `guide-manifest.json` |
| `--guide` | `guide-manifest.json` 的路径；只能和 `--layered` 一起用 |

## 2. 证据分层：输出的是什么

| 产物 | 层级 | 说明 |
|---|---|---|
| 跨模块 import 边 | `observed` | 由 [drift_checker](../drift_checker/README.md) 确定性提取，每条带 `file:line` 与语句原文 |
| 一级目录 = 模块 | `candidate` | **推断**：目录名只是 `observed` 证据之一，不等于业务边界（GLOSSARY：实体 ≠ 目录） |
| 关系的存在性 | `candidate` | 由 `observed` 边派生，但「值得画进架构图」仍需人判断 |
| 公共基础模块标注 | `candidate` | 被 ≥60% 业务模块依赖的模块，注释里标 `candidate: shared-foundation` |

**红线**：

1. 生成的 `.c4` 头部固定写明 `STATUS: CANDIDATE (generated from observed imports; requires human confirmation)`。
2. `candidate.json` 中每个模块、每条边都标 `status: "candidate"`、`evidence_layer: "observed"`；整个文件 `requires_human_confirmation: true`。
3. 生成器**没有任何写 `confirmed` 的路径**：它既不读也不写确认状态，确认动作由人在地图维护流程中完成。
4. 默认拒绝覆盖已存在的 `--out`——那可能是人工已确认的图纸。

## 3. 生成的 `.c4` 长什么样

```text
// STATUS: CANDIDATE (generated from observed imports; requires human confirmation)
specification {
  element application
  element module   // 候选业务模块：按一级目录划分，需人工确认
}
model {
  application application 'Application' {
    module inventory 'inventory' {
      link ../inventory            // 指向一级目录：drift_checker 据此判定模块元素
      link ../inventory/stock.py   // 样例文件，便于人工下钻核对
    }
    ...
    orders -> payments 'imports (1 evidence)' {
      link ../orders/service.py    // 代表性证据
    }
  }
}
views {
  view index { include *; include application.*; autoLayout TopBottom }
  view orders_detail of orders { include *; autoLayout LeftRight }   // 每个模块一个钻取视图
}
// ---- TODO: 人工确认事项（needs_confirmation）----
// needs_confirmation: 模块 shared 被 4 / 4 个业务模块依赖，候选标注为 shared-foundation；请确认它确实是公共基础模块
```

**零漂移保证**：每条 declared 关系都对应至少一条 `observed` import，且不声明任何源码里不存在的边，所以生成后立即对账必然 `no drift`——这是生成器的自检（`self_check`），也是对它自身的回归测试。零漂移只说明「草稿与源码一致」，**不说明**「模块划分是对的」；后者永远需要人确认。

## 4. 诚实标注：拿不准的地方一律列入待确认

| 情形 | 输出 | 不做的事 |
|---|---|---|
| 空目录 / 无业务目录 | `unknown: 没有识别到任何一级业务目录` | 不编造模块 |
| 没有跨模块 import | `unknown: no cross-module edges observed` | 不生成任何边 |
| 模块与其他模块毫无往来 | 标为 `island`，列入 `needs_confirmation` | 不猜一条边把它连上 |
| 模块被多数模块依赖 | 标为 `candidate: shared-foundation` | 不直接命名为「公共模块」并当作事实 |
| `tests/` `docs/` `scripts/` 等 | 跳过并记入 `skipped_dirs` | 不把测试对源码的 import 当成业务依赖 |
| `--out` 写到 repo 之外 | 仍生成，但 `self_check=PARSE_ERROR` | 不假装成功 |

## 5. 已知边界

1. **模块 = 一级目录**。多级目录（`src/main/java/com/x/y/`）下的真实边界无法识别，生成器会把整个 `src` 当成一个模块——这正是需要人工调整的地方。
2. **只看 import**。回调、事件总线、依赖注入、反射、SPI 产生的依赖不可见（与 `drift_checker` 的盲点一致）；这类模块会被标为孤岛，提示人确认。
3. **同一条边只生成一条关系**，即使源码里有 10 处 import。关系标题写明证据条数，`candidate.json` 保留代表性 `file:line`；完整证据可用 `archatlas check` 查。
4. **不推断方向语义**（调用 / 读写 / 发布订阅），关系标题统一为 `imports`。
5. **不处理已有模型的仓库**：`--out` 已存在时默认拒绝，就是为了避免覆盖人工成果。

## 6. 文件

| 路径 | 作用 |
|---|---|
| [generator.py](generator.py) | 扫描（模块 / 边 / 公共基础 / 孤岛 / 待确认事项）、LikeC4 渲染、`candidate.json` |
| [cli.py](cli.py) | 参数、防覆盖、写入、`self_check` |
| [../../tests/test_init_generator.py](../../tests/test_init_generator.py) | 16 个用例：三夹具零漂移、头部标记、防覆盖、空目录 / 单模块 / 孤岛诚实标注、非业务目录跳过、失败路径 |
