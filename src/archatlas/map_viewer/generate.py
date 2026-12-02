"""地图数据组装与单文件 HTML 生成。

数据模型（内嵌到 HTML 的 JSON）：
- ``modules``：模块卡片，含声明的 description 与子元素数；
- ``edges``：跨模块边，按对账分类 ``matched`` / ``undeclared_dependency`` / ``missing_in_code``，
  每条带 declared（模型行号）与 observed（file:line）证据；
- ``notReconciled``：未参与对账的关系及原因；
- ``tree``：元素树，供下钻视图渲染模块内部的嵌套子组件与模块内关系；
- ``intraRelations``：模块内部关系（模块内元素的连边）。
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

from archatlas.drift_checker.model import load_declared
from archatlas.drift_checker.observed import extract_observed
from archatlas.drift_checker.report import reconcile
from archatlas.map_viewer.model_tree import load_model_tree

TEMPLATE = Path(__file__).with_name("template.html")
SCRIPT = Path(__file__).with_name("viewer.js")


def build_payload(repo: Path, model: Path) -> dict[str, Any]:
    declared = load_declared(model, repo)
    observed = extract_observed(repo)
    report = reconcile(repo.as_posix(), model.as_posix(), declared, observed)
    tree = load_model_tree(model, repo)

    edges: list[dict[str, Any]] = []
    for category, items in (
        ("matched", report.matched),
        ("undeclared_dependency", report.undeclared_dependency),
        ("missing_in_code", report.missing_in_code),
    ):
        for edge in items:
            item = edge.to_dict()
            item["status"] = category
            edges.append(item)
    edges.sort(key=lambda edge: (edge["source"], edge["target"]))

    descriptions = {element["fqn"]: element for element in _walk(tree["elements"])}
    modules = []
    for name in report.modules:
        module_element = next(
            (element for element in descriptions.values() if element.get("module") == name and element["kind"] == "domain"),
            None,
        )
        modules.append(
            {
                "name": name,
                "fqn": module_element["fqn"] if module_element else None,
                "description": module_element.get("description") if module_element else None,
                "elementCount": sum(1 for element in descriptions.values() if element.get("module") == name),
            }
        )

    intra = [
        relation
        for relation in tree["relations"]
        if relation.get("sourceModule") and relation["sourceModule"] == relation.get("targetModule")
    ]
    return {
        "repo": report.repo,
        "model": report.model,
        "modules": modules,
        "edges": edges,
        "summary": {**report.summary(), "not_reconciled": len(report.not_reconciled)},
        "hasDrift": report.has_drift,
        "notReconciled": [dict(item) for item in report.not_reconciled],
        "tree": tree["elements"],
        "intraRelations": intra,
    }


def _walk(nodes: list[dict[str, Any]]):
    for node in nodes:
        yield node
        yield from _walk(node.get("children", []))


def render_html(payload: dict[str, Any]) -> str:
    template = TEMPLATE.read_text(encoding="utf-8")
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    repo_name = Path(payload["repo"]).resolve().name or payload["repo"]
    title = html.escape(f"ArchAtlas · {repo_name} 架构活地图")
    replacements = {
        "__TITLE__": title,
        "__DATA__": data,
        "__SCRIPT__": SCRIPT.read_text(encoding="utf-8"),
    }
    return re.sub(r"__TITLE__|__DATA__|__SCRIPT__", lambda match: replacements[match.group(0)], template)


def generate(repo: Path, model: Path, out: Path) -> dict[str, Any]:
    payload = build_payload(repo, model)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_html(payload), encoding="utf-8")
    return payload
