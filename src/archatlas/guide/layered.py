"""把 ``archatlas init`` 的扫描结果投影成三层候选 LikeC4，并给出同构的视图计划。

L0 保留全部一级模块，超预算就在 manifest 里判失败，不靠删节点装成合格总图。
L1 每个模块一张：容器必留；子包要么全部放上，要么全部改去 L2，避免半展开丢边；
邻居按名字顺序能放进 8/8 才放。边上只留至少一端是当前模块的 ``biz``，邻居和邻居之间的边不画。
人话动词留空占位。

不生成 dynamic view。空场景和父子 actor 混用会让 LikeC4 1.61.1 打出
「Sequence view does not support nested actors」，同时退出码仍可能是 0。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from archatlas.guide.budget import AUDIT, MODULE, OVERVIEW, STORY, SUBPACKAGE, BudgetResult, evaluate_budget, fit_selection
from archatlas.init_gen.generator import HEADER, Draft, ModuleCandidate, _link_prefix, _link_value

_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

_LAYERED_NOTE = """//
// LAYERED CANDIDATE (archatlas.guide/0.2)
// L0 overview：应用容器 + 全部一级模块。容器父节点计入节点数；超预算会写进 guide-manifest，不删节点装合格。
// L1 module：每个模块一张，节点不超过 8，排除 detail / code / reverse。
// L2 subpackage 与 audit：子包和工程体检，不占用 L0/L1 的 8 节点上限。
// 人话都是 inferred 占位。本生成器不会把任何句子写成 confirmed。
// 不生成 dynamic view：LikeC4 1.61.1 对嵌套 actor 会报错但退出码仍可能是 0。
"""


@dataclass(frozen=True)
class ProjectedEdge:
    """视图上的一条边。kind 在人话层只能是 biz。"""

    source: str
    target: str
    kind: str
    evidence: str


@dataclass(frozen=True)
class ProjectedNode:
    """manifest 里的一个节点。职责句子的证据级别与路径的证据级别分开。"""

    id: str
    display_name: str
    layer: str
    responsibility: str
    evidence: str
    source_evidence: str | None
    source_paths: tuple[str, ...]


@dataclass(frozen=True)
class ProjectedView:
    """一张计划中的视图。``emit_c4`` 为假时只出现在 manifest（目前是待填写的故事）。"""

    id: str
    title: str
    layer: str
    narration: str
    narration_evidence: str
    node_ids: tuple[str, ...]
    edges: tuple[ProjectedEdge, ...]
    omitted: tuple[str, ...]
    recommended_next: tuple[tuple[str, str], ...]
    includes: tuple[str, ...]
    layout: str
    emit_c4: bool
    budget: BudgetResult
    suppressed_edges: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Projection:
    """一次分层投影：节点、视图、以及 init 已经收集的待确认事项。"""

    app_name: str
    nodes: tuple[ProjectedNode, ...]
    views: tuple[ProjectedView, ...]
    notes: tuple[str, ...]


def project_layered(draft: Draft, app_name: str) -> Projection:
    """从候选草稿投影 L0/L1/L2。不读取人工确认，也不写 ``confirmed``。"""
    pairs = _module_pairs(draft)
    sub_by_module = {module.name: _subpackages(draft.repo, module) for module in draft.modules}
    nodes = [_app_node(app_name)]
    for module in draft.modules:
        nodes.append(_module_node(module))
        for name, files in sub_by_module[module.name]:
            nodes.append(_subpackage_node(module.name, name, files))
    views = [_overview_view(draft, app_name, pairs)]
    for module in draft.modules:
        views.append(_module_view(draft, app_name, module, sub_by_module[module.name], pairs))
        views.append(_subpackage_view(app_name, module.name, sub_by_module[module.name]))
    views.append(_story_view())
    views.append(_audit_view(draft, app_name, pairs))
    return Projection(app_name, tuple(nodes), tuple(views), tuple(draft.notes))


def _specification_lines() -> list[str]:
    """写出元素规格。``size`` / ``textSize`` 决定节点在整图缩放前的字号。

    大屏上的小窗口会把整张总览缩进视口，图内文字跟着一起变小。
    application 用 xl/lg，module 用 lg/lg，让总览和模块图在常规窗口里仍能读清。
    subpackage 用 md/md，子包图保持紧凑。
    """
    return [
        "specification {",
        "  element application {",
        "    style {",
        "      size xl",
        "      textSize lg",
        "    }",
        "  }",
        "  element module {",
        "    style {",
        "      size lg",
        "      textSize lg",
        "    }",
        "  }",
        "  element subpackage {",
        "    style {",
        "      size md",
        "      textSize md",
        "    }",
        "  }",
        "  relationship biz",
        "  relationship detail",
        "  relationship code",
        "  relationship reverse",
        "}",
    ]


def render_layered_c4(draft: Draft, app_name: str, out: Path | None = None) -> str:
    """渲染可被 drift_checker 对账的三层候选 ``.c4``。每条跨模块边恰好对应一条 observed import。"""
    projection = project_layered(draft, app_name)
    prefix = _link_prefix(draft.repo, out)
    sub_by_module = {module.name: _subpackages(draft.repo, module) for module in draft.modules}
    lines = [HEADER.rstrip("\n"), _LAYERED_NOTE.rstrip("\n"), ""]
    lines += [
        *_specification_lines(),
        "",
        "model {",
        f"  application {app_name} {_c4_string('Application')} {{",
        "    description " + _c4_string("inferred 占位。模块按一级目录划分，关系是源码里观测到的跨模块 import，都还不是 confirmed。"),
        "",
    ]
    for module in draft.modules:
        lines.append(f"    module {module.name} {_c4_string(module.name)} {{")
        lines.append(f"      link {_link_value(prefix, module.name)}")
        for sample in module.sample_files:
            lines.append(f"      link {_link_value(prefix, sample)}")
        for name, files in sub_by_module[module.name]:
            lines.append(f"      subpackage {name} {_c4_string(name)} {{")
            lines.append(f"        link {_link_value(prefix, files[0])}")
            lines.append("      }")
        lines.append("    }")
        lines.append("")
    lines.append("    // 每条边都是 observed import。动词留空，避免把引用次数写成业务动作。")
    for edge in draft.edges:
        representative = edge.representative
        lines.append(f"    {edge.source} -[biz]-> {edge.target} {_c4_string('待填写动词')} {{")
        lines.append(
            "      description "
            + _c4_string(f"inferred 占位。observed import {len(edge.evidence)} 处，不能当成已经确认的业务动作。")
        )
        lines.append(f"      link {_link_value(prefix, representative.file)}")
        lines.append("    }")
    lines += ["  }", "}", "", "views {"]
    for view in projection.views:
        if not view.emit_c4:
            continue
        lines += _render_view(view, app_name)
    lines += [
        "}",
        "",
        "// story 不写进本文件：请人工添加 4 到 7 步的 dynamic view，参与者只用模块级元素。",
        "// ---- TODO: 人工确认事项（needs_confirmation）----",
    ]
    for note in draft.notes:
        lines.append(f"// {note}")
    lines.append("")
    return "\n".join(lines)


def _overview_view(draft: Draft, app_name: str, pairs: list[tuple[str, str]]) -> ProjectedView:
    """L0：容器加上全部一级模块。省略名单永远为空，超预算只反映在 passed 上。"""
    module_ids = [module_node_id(module.name) for module in draft.modules]
    node_ids = [app_node_id(app_name), *module_ids]
    names = {module.name for module in draft.modules}
    edges = _edges_among(names, pairs)
    narration = "inferred 占位。方框是一级目录，连线是观测到的跨模块 import。职责句子还没有人工填写。"
    budget = evaluate_budget(OVERVIEW, node_ids, [(edge.source, edge.target, edge.kind) for edge in edges])
    if not budget.passed:
        narration += " 本屏超过密度上限，不能把它当成已经控密的总图。"
    nxt = [(f"module_{module.name}", f"进入模块 {module.name}") for module in draft.modules]
    nxt.append(("audit_engineering", "打开工程体检"))
    return ProjectedView(
        id="overview",
        title="这些一级目录怎样互相引用？",
        layer=OVERVIEW,
        narration=narration,
        narration_evidence="inferred",
        node_ids=tuple(node_ids),
        edges=tuple(edges),
        omitted=(),
        recommended_next=tuple(nxt),
        includes=(app_name, f"{app_name}.*"),
        layout="TopBottom",
        emit_c4=True,
        budget=budget,
    )


def _module_view(
    draft: Draft,
    app_name: str,
    module: ModuleCandidate,
    subs: list[tuple[str, list[str]]],
    pairs: list[tuple[str, str]],
) -> ProjectedView:
    """L1：容器必留。子包要么全留，要么全去 L2。邻居放得下才放。"""
    del draft
    child_names = [name for name, _files in subs]
    child_ids = [subpackage_node_id(module.name, name) for name in child_names]
    neighbors = sorted(
        {
            other
            for source, target in pairs
            if module.name in (source, target)
            for other in (source, target)
            if other != module.name
        }
    )
    shown_children = 1 + len(child_names) <= 8
    selected, omitted_neighbors = fit_selection(
        required_names(module.name, child_names, shown_children),
        neighbors,
        pairs,
        max_nodes=8,
        max_edges=8,
    )
    node_ids = [module_node_id(module.name)]
    if shown_children:
        node_ids.extend(child_ids)
    node_ids.extend(module_node_id(name) for name in selected if name != module.name and not name.startswith("sub:"))
    canvas_modules = {name for name in selected if not name.startswith("sub:")}
    focus = module_node_id(module.name)
    among = _edges_among(canvas_modules, pairs)
    edges = [edge for edge in among if focus in (edge.source, edge.target)]
    suppressed = tuple((edge.source, edge.target) for edge in among if focus not in (edge.source, edge.target))
    omitted: list[str] = []
    if not shown_children:
        omitted.extend(child_ids)
    omitted.extend(module_node_id(name) for name in omitted_neighbors)
    narration = f"inferred 占位。这一屏只看 {module.name} 和放得下的直接协作者，不展开 detail 边。"
    if omitted:
        narration += " 没画上的节点在 omitted 里，可以去它们自己的模块视图或工程体检。"
    budget = evaluate_budget(MODULE, node_ids, [(edge.source, edge.target, edge.kind) for edge in edges], omitted)
    includes: list[str] = ["*"] if shown_children else [f"{app_name}.{module.name}"]
    for name in selected:
        if name == module.name or name.startswith("sub:"):
            continue
        includes.append(f"{app_name}.{name}")
    return ProjectedView(
        id=f"module_{module.name}",
        title=f"{module.name}：它和谁直接协作？",
        layer=MODULE,
        narration=narration,
        narration_evidence="inferred",
        node_ids=tuple(node_ids),
        edges=tuple(edges),
        omitted=tuple(omitted),
        recommended_next=(
            (f"subpackage_{module.name}", "看下一级目录"),
            ("overview", "回到总览"),
            ("audit_engineering", "打开工程体检"),
        ),
        includes=tuple(includes),
        layout="LeftRight",
        emit_c4=True,
        budget=budget,
        suppressed_edges=suppressed,
    )


def required_names(module_name: str, child_names: list[str], shown_children: bool) -> list[str]:
    """L1 必选集合。子包用 ``sub:`` 前缀占节点名额，它们不是模块边的端点。"""
    if shown_children:
        return [module_name, *[f"sub:{name}" for name in child_names]]
    return [module_name]


def _subpackage_view(app_name: str, module_name: str, subs: list[tuple[str, list[str]]]) -> ProjectedView:
    """L2：模块容器和它的直接子包。没有子包时只留容器，并写明没观测到下一级目录。"""
    node_ids = [module_node_id(module_name)]
    node_ids.extend(subpackage_node_id(module_name, name) for name, _files in subs)
    if subs:
        narration = f"inferred 占位。这里只列出 {module_name} 的下一级目录，不把它们画回总图。"
    else:
        narration = f"inferred 占位。没有观测到 {module_name} 的下一级目录，所以这一屏只有模块自己。"
    budget = evaluate_budget(SUBPACKAGE, node_ids, [])
    return ProjectedView(
        id=f"subpackage_{module_name}",
        title=f"{module_name} 的下一级目录里有什么？",
        layer=SUBPACKAGE,
        narration=narration,
        narration_evidence="inferred",
        node_ids=tuple(node_ids),
        edges=(),
        omitted=(),
        recommended_next=((f"module_{module_name}", "回到模块协作"), ("overview", "回到总览")),
        includes=("*", f"{app_name}.{module_name}.*"),
        layout="LeftRight",
        emit_c4=True,
        budget=budget,
    )


def _story_view() -> ProjectedView:
    """故事只留 manifest 占位，不写 dynamic view。"""
    narration = (
        "尚未生成 dynamic view。静态 import 只证明引用存在，不证明运行时顺序。"
        "请人工写成 4 到 7 步，参与者只用模块级元素，不要把父子元素放进同一步。"
    )
    budget = evaluate_budget(STORY, [], [])
    return ProjectedView(
        id="story_pending",
        title="待填写：一次操作怎样走完？",
        layer=STORY,
        narration=narration,
        narration_evidence="inferred",
        node_ids=(),
        edges=(),
        omitted=(),
        recommended_next=(("overview", "回到总览"),),
        includes=(),
        layout="",
        emit_c4=False,
        budget=budget,
    )


def _audit_view(draft: Draft, app_name: str, pairs: list[tuple[str, str]]) -> ProjectedView:
    """工程体检视图。密度上限不适用，循环和上帝模块写在 diagnostics 里，不往 L0 加边。"""
    node_ids = [app_node_id(app_name), *[module_node_id(module.name) for module in draft.modules]]
    edges = _edges_among({module.name for module in draft.modules}, pairs)
    narration = "工程体检不是默认导览。循环、高扇入和漂移见 guide-manifest.json 的 diagnostics，不往总图上加边。"
    budget = evaluate_budget(AUDIT, node_ids, [(edge.source, edge.target, edge.kind) for edge in edges])
    return ProjectedView(
        id="audit_engineering",
        title="工程体检：循环、高扇入和漂移在哪里？",
        layer=AUDIT,
        narration=narration,
        narration_evidence="inferred",
        node_ids=tuple(node_ids),
        edges=tuple(edges),
        omitted=(),
        recommended_next=(("overview", "回到总览"),),
        includes=("*", f"{app_name}.*"),
        layout="TopBottom",
        emit_c4=True,
        budget=budget,
    )


def _render_view(view: ProjectedView, app_name: str) -> list[str]:
    """把一张投影视图写成 LikeC4。``of`` 用全限定名，只加在模块和子包视图上。"""
    header = f"  view {view.id}"
    if view.layer in {MODULE, SUBPACKAGE}:
        module_name = view.id.split("_", 1)[1]
        header += f" of {app_name}.{module_name}"
    lines = [
        header + " {",
        f"    // archatlas:layer={view.layer}",
        f"    title {_c4_string(view.title)}",
        f"    description {_c4_string(view.narration)}",
    ]
    for target in view.includes:
        lines.append(f"    include {target}")
    if view.layer in {OVERVIEW, MODULE}:
        lines += [
            "    exclude * -> * where kind is detail",
            "    exclude * -> * where kind is code",
            "    exclude * -> * where kind is reverse",
        ]
    for source, target in view.suppressed_edges:
        lines.append(f"    exclude {_manifest_endpoint(app_name, source)} -> {_manifest_endpoint(app_name, target)}")
    if view.layout:
        lines.append(f"    autoLayout {view.layout}")
    lines += ["  }", ""]
    return lines


def _app_node(app_name: str) -> ProjectedNode:
    """应用容器。它是候选分组，不是从某个目录观测到的模块。"""
    return ProjectedNode(
        id=app_node_id(app_name),
        display_name=app_name,
        layer=OVERVIEW,
        responsibility="待填写一句话：这套系统对外做成什么。当前只是把一级目录收进同一个应用容器。",
        evidence="inferred",
        source_evidence=None,
        source_paths=(),
    )


def _module_node(module: ModuleCandidate) -> ProjectedNode:
    """一级目录节点。路径是 observed，职责句子是 inferred。"""
    return ProjectedNode(
        id=module_node_id(module.name),
        display_name=module.name,
        layer=MODULE,
        responsibility="待填写一句话职责。目录名只说明文件放在哪里，不是已确认的业务边界。",
        evidence="inferred",
        source_evidence="observed",
        source_paths=tuple(module.source_files),
    )


def _subpackage_node(module_name: str, name: str, files: list[str]) -> ProjectedNode:
    """子包节点。同样不把目录名升格成确认过的职责。"""
    return ProjectedNode(
        id=subpackage_node_id(module_name, name),
        display_name=name,
        layer=SUBPACKAGE,
        responsibility=f"待填写一句话职责。它是 {module_name} 下面的目录 {name}。",
        evidence="inferred",
        source_evidence="observed",
        source_paths=tuple(files),
    )


def _subpackages(repo: Path, module: ModuleCandidate) -> list[tuple[str, list[str]]]:
    """按模块下的第一级子目录分组。文件直接放在模块根上时不算子包。"""
    groups: dict[str, list[str]] = {}
    for relative in module.source_files:
        parts = relative.split("/")
        if len(parts) < 3:
            continue
        folder = parts[1]
        if not _IDENT.fullmatch(folder):
            continue
        if folder.startswith("__"):
            continue
        if not (repo / parts[0] / folder).is_dir():
            continue
        groups.setdefault(folder, []).append(relative)
    return [(name, groups[name]) for name in sorted(groups)]


def _module_pairs(draft: Draft) -> list[tuple[str, str]]:
    """候选边的模块对，按端点排序去重。"""
    return sorted({(edge.source, edge.target) for edge in draft.edges})


def _manifest_endpoint(app_name: str, node_id: str) -> str:
    """把 ``module:orders`` 写成 LikeC4 全限定名 ``application.orders``。"""
    body = node_id.split(":", 1)[1] if ":" in node_id else node_id
    return f"{app_name}.{body}"


def _edges_among(names: set[str], pairs: list[tuple[str, str]]) -> list[ProjectedEdge]:
    """两端都在 ``names`` 里的 biz 边。"""
    found = [
        ProjectedEdge(module_node_id(source), module_node_id(target), "biz", "observed")
        for source, target in pairs
        if source in names and target in names and source != target
    ]
    return sorted(found, key=lambda edge: (edge.source, edge.target, edge.kind))


def app_node_id(app_name: str) -> str:
    """应用容器的 manifest id。"""
    return f"app:{app_name}"


def module_node_id(name: str) -> str:
    """一级模块的 manifest id。"""
    return f"module:{name}"


def subpackage_node_id(module_name: str, name: str) -> str:
    """子包的 manifest id。"""
    return f"subpackage:{module_name}.{name}"


def _c4_string(value: str) -> str:
    """写成 LikeC4 单引号字符串。"""
    escaped = value.replace("\\", "\\\\").replace("'", "\\'")
    return f"'{escaped}'"
