"""L0/L1 视图密度与 LikeC4 谓词门禁。

节点计数把容器父节点算进去：LikeC4 1.61.1 的 scoped ``include *`` 会把父元素放进
``nodes``。L1 上限是 8 个节点、8 条边，并且不得混入 ``detail`` / ``code`` / ``reverse``。
``audit`` 与 ``subpackage`` 不套这道 8 节点上限。

谓词只做文本检查，不代替 ``likec4 export json`` 的布局计数：
``include **`` 与 ``include -> *`` / ``include * ->`` 写在同一张 L0/L1 里会把下钻打成毛线球；
父元素和它的某一个子元素同时 ``include``、又没有 ``include parent.*`` 时，未点名的兄弟边会静默消失。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

OVERVIEW = "overview"
MODULE = "module"
SUBPACKAGE = "subpackage"
STORY = "story"
AUDIT = "audit"

LAYERS = (OVERVIEW, MODULE, SUBPACKAGE, STORY, AUDIT)

# L0/L1 人话层不允许出现的关系 kind。detail 是任务里的硬约束，code/reverse 会把工程边画回导览。
_HUMAN_FORBIDDEN_KINDS = frozenset({"detail", "code", "reverse"})

LAYER_BUDGETS: dict[str, dict[str, Any]] = {
    OVERVIEW: {"max_nodes": 8, "max_edges": 8, "forbidden_kinds": _HUMAN_FORBIDDEN_KINDS},
    MODULE: {"max_nodes": 8, "max_edges": 8, "forbidden_kinds": _HUMAN_FORBIDDEN_KINDS},
    SUBPACKAGE: {"max_nodes": None, "max_edges": None, "forbidden_kinds": frozenset()},
    STORY: {"max_nodes": 8, "max_edges": 8, "forbidden_kinds": _HUMAN_FORBIDDEN_KINDS},
    AUDIT: {"max_nodes": None, "max_edges": None, "forbidden_kinds": frozenset()},
}

_LAYER_COMMENT = re.compile(r"archatlas:layer=(overview|module|subpackage|story|audit)\b")
_DESCENDANTS = re.compile(r"\binclude\s+\S*\*\*")
_NEIGHBOR_WILD = re.compile(r"\binclude\s+(?:->\s*\*|\*\s*->)")
_DETAIL_EXCLUDE = re.compile(r"\bexclude\b[^\n]*\bkind\s+is\s+detail\b")
_DETAIL_INCLUDE = re.compile(r"\binclude\b[^\n]*\bkind\s+is\s+detail\b")
_INCLUDE_TARGET = re.compile(r"\binclude\s+(\S+)")


@dataclass(frozen=True)
class BudgetResult:
    """一张视图的密度结论。``passed`` 为假时 ``violations`` 非空。"""

    max_nodes: int | None
    max_edges: int | None
    actual_nodes: int
    actual_edges: int
    container_counts: bool
    passed: bool
    violations: tuple[str, ...]
    omitted: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        """序列化成 guide-manifest 的 ``nodeBudget``。"""
        return {
            "maxNodes": self.max_nodes,
            "maxEdges": self.max_edges,
            "actualNodes": self.actual_nodes,
            "actualEdges": self.actual_edges,
            "containerCounts": self.container_counts,
            "countSource": "projected",
            "passed": self.passed,
            "violations": list(self.violations),
            "omitted": list(self.omitted),
        }


def fit_selection(
    required: list[str],
    optional: list[str],
    edges: list[tuple[str, str]],
    *,
    max_nodes: int,
    max_edges: int,
) -> tuple[list[str], list[str]]:
    """按给定顺序尽量纳入可选节点，使节点数与诱导边数都不超过上限。

    ``required`` 永远保留，即使它自己已经超预算；超预算由 ``evaluate_budget`` 报出，
    这里不偷偷丢掉必选节点。可选节点放不下就记入省略列表，换下一个继续试。
    """
    selected = list(required)
    omitted: list[str] = []
    for node in optional:
        trial = [*selected, node]
        if len(trial) > max_nodes or _induced_count(trial, edges) > max_edges:
            omitted.append(node)
            continue
        selected = trial
    return selected, omitted


def evaluate_budget(
    layer: str,
    node_ids: list[str],
    edges: list[tuple[str, str, str]],
    omitted: list[str] | None = None,
) -> BudgetResult:
    """对照该层预算检查节点数、边数和禁止的关系 kind。"""
    if layer not in LAYER_BUDGETS:
        raise ValueError(f"未知视图层 {layer!r}")
    spec = LAYER_BUDGETS[layer]
    violations: list[str] = []
    actual_nodes = len(node_ids)
    actual_edges = len(edges)
    max_nodes = spec["max_nodes"]
    max_edges = spec["max_edges"]
    if max_nodes is not None and actual_nodes > max_nodes:
        violations.append(f"{layer} 节点 {actual_nodes} 超过上限 {max_nodes}（容器父节点计入）")
    if max_edges is not None and actual_edges > max_edges:
        violations.append(f"{layer} 边 {actual_edges} 超过上限 {max_edges}")
    forbidden: frozenset[str] = spec["forbidden_kinds"]
    for source, target, kind in edges:
        if kind in forbidden:
            violations.append(f"{layer} 混入了 {kind} 边 {source} -> {target}")
    return BudgetResult(
        max_nodes=max_nodes,
        max_edges=max_edges,
        actual_nodes=actual_nodes,
        actual_edges=actual_edges,
        container_counts=layer in {OVERVIEW, MODULE, SUBPACKAGE},
        passed=not violations,
        violations=tuple(violations),
        omitted=tuple(omitted or ()),
    )


def lint_tagged_views(source: str) -> list[str]:
    """检查带 ``archatlas:layer`` 注释的视图。没打标的旧视图不参与这道门禁。"""
    findings: list[str] = []
    for view_id, body in extract_view_bodies(source):
        layer = layer_of(body)
        if layer is None:
            continue
        findings.extend(lint_view_predicate(view_id, layer, body))
    return findings


def lint_view_predicate(view_id: str, layer: str, body: str) -> list[str]:
    """对一张 L0/L1 视图做谓词文本门禁。其它层返回空列表。"""
    if layer not in {OVERVIEW, MODULE}:
        return []
    code = _code_only(body)
    findings: list[str] = []
    if _DESCENDANTS.search(code) and _NEIGHBOR_WILD.search(code):
        findings.append(f"{view_id}: L0/L1 同时展开了全部子孙（**）和双向邻居（include -> * / * ->）")
    if not _DETAIL_EXCLUDE.search(code):
        findings.append(f"{view_id}: L0/L1 没有 exclude kind is detail")
    if _DETAIL_INCLUDE.search(code):
        findings.append(f"{view_id}: L0/L1 用 include 放进了 detail 边")
    findings.extend(find_partial_expansion(view_id, body))
    return findings


def find_partial_expansion(view_id: str, body: str) -> list[str]:
    """找出「父元素和部分子元素同时 include、却没有 parent.*」的半展开。

    LikeC4 在这种视图里会丢掉没被点名的兄弟边，节点数看起来仍然合格。
    """
    code = _code_only(body)
    targets = [item.rstrip(";") for item in _INCLUDE_TARGET.findall(code)]
    present = set(targets)
    wild_parents: set[str] = set()
    children: dict[str, list[str]] = {}
    for target in targets:
        if target in {"*", "**"} or target.startswith("->") or "->" in target:
            continue
        if "*" in target:
            if target.endswith(".**"):
                wild_parents.add(target[: -3])
            elif target.endswith(".*"):
                wild_parents.add(target[: -2])
            continue
        if "." not in target:
            continue
        parent, _, _child = target.rpartition(".")
        children.setdefault(parent, []).append(target)
    findings: list[str] = []
    for parent in sorted(children):
        if parent in wild_parents or parent not in present:
            continue
        findings.append(
            f"{view_id}: {parent} 被半展开（包含了 {', '.join(children[parent])}，"
            f"但没有 include {parent}.*），未点名的兄弟边会消失"
        )
    return findings


def layer_of(body: str) -> str | None:
    """从视图正文的 ``archatlas:layer=`` 注释读取层类型；没有则返回 None。"""
    match = _LAYER_COMMENT.search(body)
    return match.group(1) if match else None


def extract_view_bodies(source: str) -> list[tuple[str, str]]:
    """抽出每个 ``view`` 的标识和原始正文（含注释）。字符串和注释里的花括号不计入深度。"""
    results: list[tuple[str, str]] = []
    index = 0
    length = len(source)
    while index < length:
        if source.startswith("//", index):
            index = _after_line(source, index)
            continue
        if source.startswith("/*", index):
            index = _after_block_comment(source, index)
            continue
        if source[index] in {"'", '"'}:
            index = _skip_string(source, index)
            continue
        if _word_at(source, index, "view"):
            cursor = index + 4
            while cursor < length and source[cursor].isspace():
                cursor += 1
            start = cursor
            while cursor < length and (source[cursor].isalnum() or source[cursor] == "_"):
                cursor += 1
            view_id = source[start:cursor]
            if not view_id:
                index += 4
                continue
            while cursor < length and source[cursor] != "{":
                if source.startswith("//", cursor):
                    cursor = _after_line(source, cursor)
                    continue
                if source.startswith("/*", cursor):
                    cursor = _after_block_comment(source, cursor)
                    continue
                if cursor < length and source[cursor] in {"'", '"'}:
                    cursor = _skip_string(source, cursor)
                    continue
                cursor += 1
            if cursor >= length:
                break
            body_start = cursor + 1
            depth = 1
            cursor = body_start
            while cursor < length and depth:
                if source.startswith("//", cursor):
                    cursor = _after_line(source, cursor)
                    continue
                if source.startswith("/*", cursor):
                    cursor = _after_block_comment(source, cursor)
                    continue
                if source[cursor] in {"'", '"'}:
                    cursor = _skip_string(source, cursor)
                    continue
                if source[cursor] == "{":
                    depth += 1
                elif source[cursor] == "}":
                    depth -= 1
                cursor += 1
            results.append((view_id, source[body_start : cursor - 1]))
            index = cursor
            continue
        index += 1
    return results


def _induced_count(nodes: list[str], edges: list[tuple[str, str]]) -> int:
    """数两端都落在 ``nodes`` 里的边。"""
    present = set(nodes)
    return sum(1 for source, target in edges if source in present and target in present and source != target)


def _code_only(body: str) -> str:
    """去掉注释和字符串，避免文案里的示例谓词触发门禁。"""
    without_block = re.sub(r"/\*.*?\*/", " ", body, flags=re.S)
    without_line = re.sub(r"//[^\n]*", " ", without_block)
    return re.sub(r"'(?:\\.|[^'])*'|\"(?:\\.|[^\"])*\"", " ", without_line)


def _word_at(source: str, index: int, word: str) -> bool:
    """判断 ``word`` 是否作为一个完整标识符出现在 ``index``。"""
    if not source.startswith(word, index):
        return False
    before = source[index - 1] if index else " "
    after_index = index + len(word)
    after = source[after_index] if after_index < len(source) else " "
    return not (before.isalnum() or before == "_") and not (after.isalnum() or after == "_")


def _after_line(source: str, index: int) -> int:
    """跳到下一行的起点；没有换行时停在文末。"""
    newline = source.find("\n", index)
    return len(source) if newline < 0 else newline + 1


def _after_block_comment(source: str, index: int) -> int:
    """跳过 ``/* ... */``；未闭合时停在文末。"""
    end = source.find("*/", index + 2)
    return len(source) if end < 0 else end + 2


def _skip_string(source: str, index: int) -> int:
    """跳过引号字符串；跨行未闭合时停在换行处，交给调用方继续扫描。"""
    quote = source[index]
    index += 1
    length = len(source)
    while index < length:
        if source[index] == "\\":
            index += 2
            continue
        if source[index] == quote:
            return index + 1
        if source[index] == "\n":
            return index
        index += 1
    return index
