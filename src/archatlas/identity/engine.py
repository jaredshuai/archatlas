"""迁移提案推导：确定性算法，输出 ``inferred`` 提案，绝不宣判身份。

推导只在「base 有、head 没有」与「head 有、base 没有」的模块之间配对；两侧都在的模块
身份默认延续（它的地址没变）。配对相似度由三路 ``observed`` 信号合成（见 Similarity.score）：

1. git ``-M`` 重命名检测（辅助信号，权重最低）；
2. 文件相对路径的 Jaccard 重叠；
3. 顶层符号的 Jaccard 重叠（权重最高：文件改名不影响符号，符号才是语义）。

阈值是确定性常量，输入相同则输出相同；没有任何 LLM 参与。所有提案 ``status`` 恒为
``requires_confirmation``：相似度高只代表「值得人看一眼」，不代表「就是它」。
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .model import Evidence, MigrationProposal, ModuleSnapshot, Similarity
from .snapshot import rename_pairs

# ---- 阈值（确定性常量）----

STRONG = 0.6  # 单一配对综合分达到此值：rename / move 的候选
WEAK_SYMBOL = 0.2  # 符号重叠不低于此但综合分未达 STRONG：证据不足，ambiguous
SPLIT_MEMBER = 0.2  # 拆分 / 合并的每个成员至少要有的符号重叠
MAX_SHARED_SYMBOLS = 12  # 报告里最多列出多少个共有符号


@dataclass(frozen=True)
class Diff:
    """两个提交之间的模块集合差异。"""

    base: dict[str, ModuleSnapshot]
    head: dict[str, ModuleSnapshot]
    removed: tuple[str, ...]  # base 有、head 没有
    added: tuple[str, ...]  # head 有、base 没有
    persisted: tuple[str, ...]  # 两侧都有
    renamed: tuple[tuple[str, str], ...]  # git -M 判定的文件重命名


def diff_modules(base: Mapping[str, ModuleSnapshot], head: Mapping[str, ModuleSnapshot], renamed: list[tuple[str, str]]) -> Diff:
    removed = tuple(sorted(set(base) - set(head)))
    added = tuple(sorted(set(head) - set(base)))
    persisted = tuple(sorted(set(base) & set(head)))
    return Diff(dict(base), dict(head), removed, added, persisted, tuple(renamed))


def similarity(source: ModuleSnapshot, target: ModuleSnapshot, renamed: list[tuple[str, str]]) -> Similarity:
    """三路信号的确定性合成。"""
    shared_files = source.files & target.files
    union_files = source.files | target.files
    file_overlap = len(shared_files) / len(union_files) if union_files else 0.0

    shared_symbols = source.symbols & target.symbols
    union_symbols = source.symbols | target.symbols
    symbol_overlap = len(shared_symbols) / len(union_symbols) if union_symbols else 0.0

    # git 判定「从 source 目录移到 target 目录」的文件，占 source 全部文件的比例
    moved = [(old, new) for old, new in renamed if old.split("/", 1)[0] == source.name and new.split("/", 1)[0] == target.name]
    git_rename_ratio = len({old for old, _ in moved}) / len(source.files) if source.files else 0.0

    return Similarity(
        file_overlap=round(file_overlap, 4),
        symbol_overlap=round(symbol_overlap, 4),
        git_rename_ratio=round(git_rename_ratio, 4),
        shared_symbols=tuple(sorted(shared_symbols))[:MAX_SHARED_SYMBOLS],
        renamed_files=tuple(moved),
    )


def propose(diff: Diff) -> list[MigrationProposal]:
    """从模块差异推导提案列表；每个 removed / added 模块至少出现在一条提案里。"""
    proposals: list[MigrationProposal] = []
    consumed_sources: set[str] = set()
    consumed_targets: set[str] = set()

    # 先算全部 (removed, added) 的相似度矩阵，避免重复计算，也便于下面的多对一识别
    matrix: dict[tuple[str, str], Similarity] = {
        (source_name, target_name): similarity(diff.base[source_name], diff.head[target_name], list(diff.renamed))
        for source_name in diff.removed
        for target_name in diff.added
    }

    # 多对一：若 ≥2 个 removed 模块对同一个 added 模块都有足够的符号重叠，这个 target 留给 merge 阶段，
    # 不能在 1→1 阶段被其中一个 source 当作 rename 独占
    merge_targets: set[str] = set()
    for target_name in diff.added:
        feeders = [source_name for source_name in diff.removed if matrix[(source_name, target_name)].symbol_overlap >= SPLIT_MEMBER]
        if len(feeders) >= 2:
            merge_targets.add(target_name)

    # 1→1：rename / move / ambiguous
    for source_name in diff.removed:
        source = diff.base[source_name]
        scored = sorted(
            ((matrix[(source_name, target_name)], target_name) for target_name in diff.added if target_name not in merge_targets and target_name not in consumed_targets),
            key=lambda item: (-item[0].score, item[1]),
        )
        if not scored:
            continue
        best, best_target = scored[0]
        if best.score >= STRONG and (best.symbol_overlap > 0 or best.file_overlap > 0):
            kind = _rename_or_move(source, diff.head[best_target])
            proposals.append(
                MigrationProposal(
                    kind=kind,
                    source_modules=(source_name,),
                    target_modules=(best_target,),
                    similarities={(source_name, best_target): best},
                    evidence=_evidence(source, diff.head[best_target], best),
                    reason=_reason_1to1(kind, best),
                )
            )
            consumed_sources.add(source_name)
            consumed_targets.add(best_target)

    # 1→N：split（一个 source 的符号被多个 target 分摊）
    for source_name in diff.removed:
        if source_name in consumed_sources:
            continue
        source = diff.base[source_name]
        members = [
            (matrix[(source_name, target_name)], target_name)
            for target_name in diff.added
            if target_name not in consumed_targets and target_name not in merge_targets
        ]
        members = sorted(((sim, name) for sim, name in members if sim.symbol_overlap >= SPLIT_MEMBER), key=lambda item: (-item[0].symbol_overlap, item[1]))
        if len(members) >= 2:
            covered: set[str] = set()
            for sim, name in members:
                covered.update(source.symbols & diff.head[name].symbols)
            proposals.append(
                MigrationProposal(
                    kind="split",
                    source_modules=(source_name,),
                    target_modules=tuple(name for _, name in members),
                    similarities={(source_name, name): sim for sim, name in members},
                    evidence=tuple(item for sim, name in members for item in _evidence(source, diff.head[name], sim)),
                    reason=f"base 模块 {source_name} 的符号分散出现在 {len(members)} 个 head 模块中，每个成员至少共享 {SPLIT_MEMBER:.0%} 符号；"
                    f"共 {len(covered)} 个符号被覆盖，需人确认这是一次拆分还是各自独立的新模块",
                )
            )
            consumed_sources.add(source_name)
            consumed_targets.update(name for _, name in members)

    # N→1：merge（多个 source 的符号汇入同一个 target）
    for target_name in diff.added:
        if target_name in consumed_targets:
            continue
        target = diff.head[target_name]
        members = [
            (matrix[(source_name, target_name)], source_name)
            for source_name in diff.removed
            if source_name not in consumed_sources
        ]
        members = sorted(((sim, name) for sim, name in members if sim.symbol_overlap >= SPLIT_MEMBER), key=lambda item: (-item[0].symbol_overlap, item[1]))
        if len(members) >= 2:
            proposals.append(
                MigrationProposal(
                    kind="merge",
                    source_modules=tuple(name for _, name in members),
                    target_modules=(target_name,),
                    similarities={(name, target_name): sim for sim, name in members},
                    evidence=tuple(item for sim, name in members for item in _evidence(diff.base[name], target, sim)),
                    reason=f"{len(members)} 个 base 模块的符号汇入同一个 head 模块 {target_name}；需人确认这是一次合并",
                )
            )
            consumed_sources.update(name for _, name in members)
            consumed_targets.add(target_name)

    # 剩余 removed：有弱匹配 → ambiguous；没有 → 单纯删除（也是 ambiguous，由人判断）
    for source_name in diff.removed:
        if source_name in consumed_sources:
            continue
        source = diff.base[source_name]
        candidates = sorted(
            ((matrix[(source_name, target_name)], target_name) for target_name in diff.added if target_name not in consumed_targets),
            key=lambda item: (-item[0].score, item[1]),
        )
        weak = [(sim, name) for sim, name in candidates if sim.symbol_overlap >= WEAK_SYMBOL]
        if weak:
            best, best_target = weak[0]
            proposals.append(
                MigrationProposal(
                    kind="ambiguous",
                    source_modules=(source_name,),
                    target_modules=(best_target,),
                    similarities={(source_name, best_target): best},
                    evidence=_evidence(source, diff.head[best_target], best),
                    reason=f"base 模块 {source_name} 消失，与 head 模块 {best_target} 共享 {best.symbol_overlap:.0%} 的顶层符号，但综合相似度 {best.score:.2f} 未达 {STRONG}；"
                    "证据不足，不判定为同一身份",
                )
            )
            consumed_targets.add(best_target)
        else:
            proposals.append(
                MigrationProposal(
                    kind="ambiguous",
                    source_modules=(source_name,),
                    target_modules=(),
                    similarities={},
                    evidence=(Evidence("file_path", f"base 模块含 {len(source.files)} 个文件、{len(source.symbols)} 个顶层符号，head 侧无任何模块与之共享符号或路径", source_name),),
                    reason=f"base 模块 {source_name} 消失且 head 侧没有相似模块：可能是删除、也可能是彻底重写；不猜测",
                )
            )

    # 剩余 added：全新模块 → new_candidate，不绑任何旧模块
    for target_name in diff.added:
        if target_name in consumed_targets:
            continue
        target = diff.head[target_name]
        proposals.append(
            MigrationProposal(
                kind="new_candidate",
                source_modules=(),
                target_modules=(target_name,),
                similarities={},
                evidence=(Evidence("file_path", f"head 模块含 {len(target.files)} 个文件、{len(target.symbols)} 个顶层符号，与任何消失模块的符号重叠低于 {WEAK_SYMBOL:.0%}", target_name),),
                reason=f"head 新增模块 {target_name}，与消失的模块没有足够结构重叠；按新模块处理，不绑定任何旧身份",
            )
        )

    # persisted 模块内部文件重命名：身份不变，只报告地址变化（不是迁移提案，列为 move）
    for module in diff.persisted:
        internal = [(old, new) for old, new in diff.renamed if old.split("/", 1)[0] == module and new.split("/", 1)[0] == module]
        if internal:
            proposals.append(
                MigrationProposal(
                    kind="move",
                    source_modules=(module,),
                    target_modules=(module,),
                    similarities={},
                    evidence=tuple(Evidence("git_rename", f"git -M 判定文件在模块内移动：{old} → {new}", new) for old, new in internal),
                    reason=f"模块 {module} 身份不变（一级目录未变），仅模块内文件移动；不需要身份迁移",
                )
            )
    return sorted(proposals, key=lambda item: (item.kind, item.source_modules, item.target_modules))


def _rename_or_move(source: ModuleSnapshot, target: ModuleSnapshot) -> str:
    """模块名变了是 rename；名字相同但目录层级变（本 Spike 只看一级目录，所以等价于文件整体移动）是 move。"""
    return "rename" if source.name != target.name else "move"


def _evidence(source: ModuleSnapshot, target: ModuleSnapshot, sim: Similarity) -> tuple[Evidence, ...]:
    items: list[Evidence] = []
    if sim.renamed_files:
        items.append(Evidence("git_rename", f"git -M 判定 {len(sim.renamed_files)} 个文件从 {source.name} 移到 {target.name}", f"{source.name}/ → {target.name}/"))
    if sim.shared_symbols:
        items.append(Evidence("symbol", f"共有顶层符号 {len(source.symbols & target.symbols)} 个：{', '.join(sim.shared_symbols)}", ", ".join(sorted(target.files))[:200]))
    if sim.file_overlap > 0:
        shared = sorted(source.files & target.files)[:8]
        items.append(Evidence("file_path", f"文件相对路径重叠 {sim.file_overlap:.0%}：{', '.join(shared)}", ", ".join(shared)))
    shared_deps = sorted(source.dependencies & target.dependencies)
    if shared_deps:
        items.append(Evidence("dependency", f"对外依赖签名重叠：{', '.join(shared_deps)}", ", ".join(shared_deps)))
    if not items:
        items.append(Evidence("symbol", "两侧没有共有符号、路径或 git 重命名证据", source.name))
    return tuple(items)


def _reason_1to1(kind: str, sim: Similarity) -> str:
    label = "重命名" if kind == "rename" else "移动"
    return (
        f"base 与 head 模块一一对齐，综合相似度 {sim.score:.2f}（符号 {sim.symbol_overlap:.2f}、路径 {sim.file_overlap:.2f}、git 重命名 {sim.git_rename_ratio:.2f}）；"
        f"结构信号支持「{label}」，但逻辑身份是否延续须由人确认"
    )
