"""从模块依赖图得出架构体检：强连通环、回边、高扇入，以及三类漂移计数。

环和扇入只用 ``observed`` / ``declared`` 的模块对，不发明新的业务边。
``forbidden`` 来自模型里的 ``// archatlas:forbid a -> b``，命中真实存在的 import 才计数。
"""
from __future__ import annotations

import re
from typing import Any

_FORBID = re.compile(
    r"(?m)^[ \t]*//\s*archatlas:forbid\s+([A-Za-z_][\w.]*)\s*->\s*([A-Za-z_][\w.]*)\s*$"
)


def fan_in_threshold(module_count: int) -> int:
    """上帝模块的入度阈值：至少 3，并且不少于「其他模块数」的 60%（向上取整）。

    两个模块之间的一条边不够称为上帝模块，避免小图里的每条依赖都报警。
    """
    if module_count <= 1:
        return 1_000_000_000
    others = module_count - 1
    ratio = (others * 60 + 99) // 100
    return max(3, ratio)


def strongly_connected_components(nodes: list[str], edges: list[tuple[str, str]]) -> list[list[str]]:
    """用 Tarjan 找出有环的强连通分量。成员按名字排序，分量再按成员列表排序。

    单节点分量只在存在自环时返回。无环图返回空列表。
    """
    adjacency = _adjacency(nodes, edges)
    index = 0
    stack: list[str] = []
    on_stack: set[str] = set()
    indices: dict[str, int] = {}
    low: dict[str, int] = {}
    components: list[list[str]] = []

    def connect(node: str) -> None:
        nonlocal index
        indices[node] = index
        low[node] = index
        index += 1
        stack.append(node)
        on_stack.add(node)
        for nxt in adjacency.get(node, []):
            if nxt not in indices:
                connect(nxt)
                low[node] = min(low[node], low[nxt])
            elif nxt in on_stack:
                low[node] = min(low[node], indices[nxt])
        if low[node] == indices[node]:
            members: list[str] = []
            while True:
                popped = stack.pop()
                on_stack.remove(popped)
                members.append(popped)
                if popped == node:
                    break
            ordered = sorted(members)
            self_loop = len(ordered) == 1 and any(src == tgt == ordered[0] for src, tgt in edges)
            if len(ordered) > 1 or self_loop:
                components.append(ordered)

    for node in sorted(adjacency):
        if node not in indices:
            connect(node)
    components.sort()
    return components


def reverse_edges(nodes: list[str], edges: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """返回能走回起点的边：``u -> v`` 且从 ``v`` 能到达 ``u``，包括自环。

    这些是环上的边，不是新的业务关系。无环图返回空列表。
    """
    adjacency = _adjacency(nodes, edges)
    reachable = {node: _reachable(node, adjacency) for node in adjacency}
    unique = _unique_edges(edges)
    found = [(src, tgt) for src, tgt in unique if src == tgt or src in reachable.get(tgt, set())]
    return sorted(found)


def find_god_modules(nodes: list[str], edges: list[tuple[str, str]]) -> list[dict[str, Any]]:
    """列出入度达到 ``fan_in_threshold`` 的模块。证据级别固定为 ``observed``。"""
    present = list(dict.fromkeys(nodes))
    indegree = {node: 0 for node in present}
    seen: set[tuple[str, str]] = set()
    for source, target in edges:
        if source == target or (source, target) in seen:
            continue
        seen.add((source, target))
        if target not in indegree:
            indegree[target] = 0
        indegree[target] += 1
    threshold = fan_in_threshold(len(indegree))
    gods = [
        {"name": name, "inDegree": indegree[name], "threshold": threshold, "evidence": "observed"}
        for name in sorted(indegree)
        if indegree[name] >= threshold
    ]
    return gods


def parse_forbid_directives(model_text: str) -> set[tuple[str, str]]:
    """读取 ``// archatlas:forbid source -> target``。只认行首注释，不把字符串里的字样当指令。"""
    return {(match.group(1), match.group(2)) for match in _FORBID.finditer(model_text)}


def classify_drift(
    undeclared: list[tuple[str, str]],
    missing: list[tuple[str, str]],
    matched: list[tuple[str, str]],
    forbidden: set[tuple[str, str]],
) -> dict[str, Any]:
    """汇总 undeclared / missing / forbidden。

    ``forbidden`` 只统计代码里确实存在的边（未声明或已匹配）。模型里写了、代码里没有的边
    仍然算 ``missing``，不算禁止依赖被违反。
    """
    undeclared_unique = sorted(set(undeclared))
    missing_unique = sorted(set(missing))
    forbidden_hits = sorted({pair for pair in set(undeclared_unique) | set(matched) if pair in forbidden})
    return {
        "undeclared": len(undeclared_unique),
        "missing": len(missing_unique),
        "forbidden": len(forbidden_hits),
        "undeclaredEdges": [_edge(src, tgt, "observed") for src, tgt in undeclared_unique],
        "missingEdges": [_edge(src, tgt, "declared") for src, tgt in missing_unique],
        "forbiddenEdges": [_edge(src, tgt, "observed") for src, tgt in forbidden_hits],
    }


def _edge(source: str, target: str, evidence: str) -> dict[str, str]:
    """把模块名收成 manifest 节点 id，并标上证据级别。"""
    return {"source": _node_id(source), "target": _node_id(target), "evidence": evidence}


def _node_id(name: str) -> str:
    """模块名加上 ``module:`` 前缀；已经是节点 id 的字符串保持原样。"""
    if name.startswith("module:") or name.startswith("app:") or name.startswith("subpackage:"):
        return name
    return f"module:{name}"


def _unique_edges(edges: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """去掉重复边，按端点排序，保证诊断输出稳定。"""
    return sorted(set(edges))


def _adjacency(nodes: list[str], edges: list[tuple[str, str]]) -> dict[str, list[str]]:
    """建邻接表。点名的节点即使没有边也留在表里。"""
    adjacency: dict[str, list[str]] = {node: [] for node in nodes}
    for source, target in edges:
        adjacency.setdefault(source, [])
        adjacency.setdefault(target, [])
        adjacency[source].append(target)
    for node in adjacency:
        adjacency[node] = sorted(set(adjacency[node]))
    return adjacency


def _reachable(start: str, adjacency: dict[str, list[str]]) -> set[str]:
    """从 ``start`` 能到达的节点，不含尚未走出去的起点本身。自环会把起点加回来。"""
    seen: set[str] = set()
    stack = list(adjacency.get(start, []))
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current)
        stack.extend(adjacency.get(current, []))
    return seen
