"""把 LikeC4 模型解析成可下钻的元素树，并提取全部关系（含模块内关系）。

与 ``spikes.drift_checker.model.load_declared`` 共用同一套词法 / 语法 / 模块绑定逻辑，
但保留 ``_Parser`` 产出的完整元素树，供地图的下钻视图渲染模块内部的嵌套子组件。
跨模块的对账结果仍以 ``load_declared`` + ``reconcile`` 为准，这里不重复对账。
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from archatlas.drift_checker.model import (
    PROPERTY_KEYWORDS,
    Element,
    Token,
    _Parser,
    _bind_modules,
    _inherit_modules,
    _resolve,
    tokenize,
)


def load_model_tree(model_path: Path, repo: Path) -> dict[str, Any]:
    """返回 {elements, relations}：元素树按嵌套输出，关系带解析后的全限定端点与所属模块。"""
    text = model_path.read_text(encoding="utf-8-sig")
    tokens = tokenize(text)
    parser = _Parser(tokens)
    parser.parse()
    elements = parser.elements
    _bind_modules(elements.values(), model_path.parent.resolve(), repo.resolve())
    _inherit_modules(element for element in elements.values() if element.parent is None)

    descriptions = _element_descriptions(tokens)
    roots = [element for element in elements.values() if element.parent is None]
    return {
        "elements": [_element_tree(root, descriptions) for root in roots],
        "relations": [_relation(raw, elements) for raw in parser.relations],
    }


def _element_descriptions(tokens: list[Token]) -> dict[str, str]:
    """基于分词流提取元素体内任意位置的 ``description``，按元素 FQN 索引。"""
    descriptions: dict[str, str] = {}
    pos = 0
    total = len(tokens)

    def skip_braced(start: int) -> int:
        depth = 1
        idx = start + 1
        while idx < total and depth:
            if tokens[idx].kind == "brace":
                depth += 1 if tokens[idx].text == "{" else -1
            idx += 1
        return idx

    def walk_scope(idx: int, scope: str) -> int:
        while idx < total:
            tok = tokens[idx]
            if tok.kind == "brace" and tok.text == "}":
                return idx + 1
            if tok.kind == "arrow" or (tok.kind == "word" and idx + 1 < total and tokens[idx + 1].kind == "arrow"):
                idx = idx + 2 if tok.kind == "arrow" else idx + 3  # 跳过 [source] arrow target
                if idx < total and tokens[idx].kind == "string":
                    idx += 1
                if idx < total and tokens[idx].kind == "brace" and tokens[idx].text == "{":
                    idx = skip_braced(idx)
                continue
            if tok.kind == "word" and tok.text.startswith("#"):
                idx += 1
                continue
            if tok.kind == "word" and scope and tok.text in PROPERTY_KEYWORDS:
                key = tok.text
                idx += 1
                if key == "link" and idx < total:
                    idx += 1
                elif idx < total and tokens[idx].kind == "string":
                    if key == "description":
                        descriptions[scope] = tokens[idx].text
                    idx += 1
                else:
                    while idx < total and tokens[idx].kind == "word" and tokens[idx].text not in PROPERTY_KEYWORDS:
                        idx += 1
                continue
            if tok.kind == "word" and idx + 1 < total and tokens[idx + 1].kind == "word":
                name = tokens[idx + 1].text
                fqn = f"{scope}.{name}" if scope else name
                idx += 2
                if idx < total and tokens[idx].kind == "string":
                    idx += 1
                if idx < total and tokens[idx].kind == "brace" and tokens[idx].text == "{":
                    idx = walk_scope(idx + 1, fqn)
                continue
            idx += 1
        return idx

    while pos < total:
        tok = tokens[pos]
        if tok.kind == "word" and tok.text == "model" and pos + 1 < total and tokens[pos + 1].kind == "brace" and tokens[pos + 1].text == "{":
            pos = walk_scope(pos + 2, "")
        elif pos + 1 < total and tokens[pos + 1].kind == "brace" and tokens[pos + 1].text == "{":
            pos = skip_braced(pos + 1)
        else:
            line = tok.line
            while pos < total and tokens[pos].line == line:
                pos += 1
    return descriptions


def _element_tree(element: Element, descriptions: dict[str, str]) -> dict[str, Any]:
    node: dict[str, Any] = {
        "fqn": element.fqn,
        "kind": element.kind,
        "name": element.name,
        "line": element.line,
    }
    if element.module:
        node["module"] = element.module
    if element.fqn in descriptions and element.module:
        node["description"] = descriptions[element.fqn]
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
