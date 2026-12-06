"""``guide-manifest.json``：分析器写给导览壳的只读契约，版本 ``archatlas.guide/0.3``。

人话字段来自分层投影，证据级别保持 ``inferred``。
循环、高扇入和漂移来自对账结果，分别标 ``observed`` 或 ``declared``。
任何 ``confirmed`` 都会在写出之前被拒绝。

``0.3`` 在 ``0.2`` 之上加了两段**人工或 Agent 撰写**的契约：

- ``flows``：业务流转的分步流程，带角色/子系统泳道；
- ``stateMachines``：挂在某个模块下的局部实体状态机。

这两段不是机器能从 import 事实里推出来的，所以生成器只负责**保留**已有内容并**校验**
它们还指得到模型里的元素；``0.2`` 的契约没有这两段，照样能读。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from archatlas.drift_checker.report import Report
from archatlas.guide.behavior import BehaviorError, parse_behavior
from archatlas.guide.budget import lint_tagged_views
from archatlas.guide.diagnostics import (
    classify_drift,
    find_god_modules,
    parse_forbid_directives,
    reverse_edges,
    strongly_connected_components,
)
from archatlas.guide.layered import Projection, ProjectedView, project_layered
from archatlas.init_gen.generator import Draft

SCHEMA_VERSION = "archatlas.guide/0.3"

#: 读得懂的契约版本。``0.2`` 没有 ``flows`` 与 ``stateMachines``，两段缺省即空。
SUPPORTED_SCHEMA_VERSIONS = ("archatlas.guide/0.2", SCHEMA_VERSION)

_EVIDENCE_KEYS = frozenset({"evidence", "narrationEvidence", "sourceEvidence"})

#: 人工/Agent 撰写的两段契约：生成器不创造它们，只保留与校验。
AUTHORED_SECTIONS = ("flows", "stateMachines")


def build_guide_manifest(
    draft: Draft,
    app_name: str,
    report: Report,
    model_text: str,
    authored: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """组装契约文档。``model_text`` 用来做谓词门禁和读取 forbid 指令。

    ``authored`` 是上一版契约里人工写的 ``flows`` 与 ``stateMachines``；它们会被
    原样保留（人写的内容机器不改写），但要先通过格式校验。
    """
    projection = project_layered(draft, app_name)
    document = manifest_from_projection(projection, report, model_text)
    # 先挂上人工撰写的两段，再统一拒绝 confirmed：作者写的 flows / stateMachines
    # 也不能绕过「机器不写 confirmed」这条门禁。
    attach_authored(document, authored)
    reject_confirmed(document)
    return document


def attach_authored(document: dict[str, Any], authored: Mapping[str, Any] | None) -> dict[str, Any]:
    """把人工撰写的 ``flows`` 与 ``stateMachines`` 挂到契约上。

    契约本身没有这两段时原样返回。格式不合法直接报错：宁可写不出文件，
    也不要写出一份读不回来的契约。
    """
    if not authored:
        return document
    present = {key: authored[key] for key in AUTHORED_SECTIONS if key in authored}
    if not present:
        return document
    parse_behavior(present)  # 格式校验：字段缺失、枚举越界、id 重复都报错
    document.update(present)
    return document


def manifest_from_projection(projection: Projection, report: Report, model_text: str) -> dict[str, Any]:
    """把投影和对账结果收成一份 JSON 对象。"""
    pairs = [(edge.source, edge.target) for edge in (*report.matched, *report.undeclared_dependency)]
    module_names = list(report.modules)
    cycles = strongly_connected_components(module_names, pairs)
    cycle_edge_set = set(pairs)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "generator": "archatlas-init-layered",
        "evidencePolicy": "机器写的人话一律是 inferred。confirmed 只能由人写入，本文件不会出现该级别。",
        "countSource": "projected",
        "views": [_view_dict(view) for view in projection.views],
        "nodes": {node.id: _node_dict(node) for node in projection.nodes},
        "diagnostics": {
            "cycles": [_cycle_dict(index, members, cycle_edge_set) for index, members in enumerate(cycles, start=1)],
            "reverseEdges": [
                {"source": f"module:{source}", "target": f"module:{target}", "evidence": "observed"}
                for source, target in reverse_edges(module_names, pairs)
            ],
            "godModules": [
                {
                    "id": f"module:{item['name']}",
                    "inDegree": item["inDegree"],
                    "threshold": item["threshold"],
                    "evidence": "observed",
                }
                for item in find_god_modules(module_names, pairs)
            ],
            "drift": classify_drift(
                [(edge.source, edge.target) for edge in report.undeclared_dependency],
                [(edge.source, edge.target) for edge in report.missing_in_code],
                [(edge.source, edge.target) for edge in report.matched],
                parse_forbid_directives(model_text),
            ),
        },
        "predicateLint": lint_tagged_views(model_text),
        "needsConfirmation": list(projection.notes),
    }


def reject_confirmed(document: dict[str, Any]) -> None:
    """遍历证据字段，发现 ``confirmed`` 就拒绝写出。"""

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key in _EVIDENCE_KEYS and item == "confirmed":
                    raise ValueError(f"{key} 不允许是 confirmed")
                walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(document)


def _view_dict(view: ProjectedView) -> dict[str, Any]:
    """序列化一张视图。"""
    return {
        "id": view.id,
        "title": view.title,
        "layer": view.layer,
        "narration": view.narration,
        "narrationEvidence": view.narration_evidence,
        "nodeBudget": view.budget.to_dict(),
        "nodeIds": list(view.node_ids),
        "edges": [
            {"source": edge.source, "target": edge.target, "kind": edge.kind, "evidence": edge.evidence}
            for edge in view.edges
        ],
        "recommendedNext": [{"viewId": view_id, "label": label} for view_id, label in view.recommended_next],
    }


def _node_dict(node: Any) -> dict[str, Any]:
    """序列化一个节点。没有路径证据时不写 ``sourceEvidence``。"""
    payload: dict[str, Any] = {
        "id": node.id,
        "displayName": node.display_name,
        "layer": node.layer,
        "responsibility": node.responsibility,
        "evidence": node.evidence,
        "sourcePaths": list(node.source_paths),
    }
    if node.source_evidence is not None:
        payload["sourceEvidence"] = node.source_evidence
    return payload


def _cycle_dict(index: int, members: list[str], edges: set[tuple[str, str]]) -> dict[str, Any]:
    """一个强连通分量，以及分量内部的边。"""
    member_set = set(members)
    internal = sorted((source, target) for source, target in edges if source in member_set and target in member_set)
    return {
        "id": f"scc-{index}",
        "members": [f"module:{name}" for name in members],
        "edges": [
            {"source": f"module:{source}", "target": f"module:{target}", "evidence": "observed"}
            for source, target in internal
        ],
        "evidence": "observed",
    }
