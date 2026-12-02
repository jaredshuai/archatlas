"""把 LikeC4 模型解析成可下钻的元素树，并提取全部关系（含模块内关系）。

与 ``spikes.drift_checker.model.load_declared`` 共用同一套词法 / 语法 / 模块绑定逻辑，
但保留 ``_Parser`` 产出的完整元素树，供地图的下钻视图渲染模块内部的嵌套子组件。
跨模块的对账结果仍以 ``load_declared`` + ``reconcile`` 为准，这里不重复对账。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from spikes.drift_checker.model import Element, _Parser, _bind_modules, _inherit_modules, _resolve, tokenize


def load_model_tree(model_path: Path, repo: Path) -> dict[str, Any]:
    """返回 {elements, relations}：元素树按嵌套输出，关系带解析后的全限定端点与所属模块。"""
    text = model_path.read_text(encoding="utf-8-sig")
    parser = _Parser(tokenize(text))
    parser.parse()
    elements = parser.elements
    _bind_modules(elements.values(), model_path.parent.resolve(), repo.resolve())
    _inherit_modules(element for element in elements.values() if element.parent is None)

    descriptions = _module_descriptions(text)
    roots = [element for element in elements.values() if element.parent is None]
    return {
        "elements": [_element_tree(root, descriptions) for root in roots],
        "relations": [_relation(raw, elements) for raw in parser.relations],
    }


def _module_descriptions(text: str) -> dict[str, str]:
    """提取模块元素（link 绑定到一级目录的 domain）自身的 description。

    只认 ``<kind> <name> '...' {`` 的下一行、缩进更深一层的 ``description '...'``；
    ``_Parser`` 不保留非 link 属性的值，所以这里按行补读，不干扰解析器。
    """
    lines = text.splitlines()
    result: dict[str, str] = {}
    for index, line in enumerate(lines):
        opener = re.match(r"^(\s*)([A-Za-z_][\w]*)\s+([A-Za-z_]\w*)\s*(?:'[^']*')?\s*\{\s*$", line)
        if not opener:
            continue
        indent = len(opener.group(1))
        for follower in lines[index + 1 : index + 3]:
            desc = re.match(r"^\s*description\s+'([^']*)'\s*$", follower)
            if desc and len(follower) - len(follower.lstrip()) > indent:
                result[opener.group(3)] = desc.group(1)
                break
    return result


def _element_tree(element: Element, descriptions: dict[str, str]) -> dict[str, Any]:
    node: dict[str, Any] = {
        "fqn": element.fqn,
        "kind": element.kind,
        "name": element.name,
        "line": element.line,
    }
    if element.module:
        node["module"] = element.module
    if element.name in descriptions and element.module:
        node["description"] = descriptions[element.name]
    source_links = [link for link in element.links if not link.startswith(("http://", "https://", "mailto:"))]
    if source_links:
        node["links"] = source_links
    if element.children:
        node["children"] = [_element_tree(child, descriptions) for child in element.children]
    return node


def _relation(raw: Any, elements: dict[str, Element]) -> dict[str, Any]:
    """把原始关系解析成全限定端点；解析失败时记录错误而不是抛出，由调用方决定。"""
    try:
        source = _resolve(elements, raw.source, raw.scope, raw.line)
        target = _resolve(elements, raw.target, raw.scope, raw.line)
    except Exception as exc:  # noqa: BLE001 - 调用方需要知道哪条关系解析失败
        return {
            "source": raw.source,
            "target": raw.target,
            "title": raw.title,
            "line": raw.line,
            "sourceModule": None,
            "targetModule": None,
            "error": str(exc),
        }
    return {
        "source": source.fqn,
        "target": target.fqn,
        "title": raw.title,
        "line": raw.line,
        "sourceModule": source.module,
        "targetModule": target.module,
    }
