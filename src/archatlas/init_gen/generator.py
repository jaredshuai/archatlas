"""从 ``observed`` 导入事实推导 LikeC4 候选草稿：``archatlas init``。

解决冷启动：在陌生仓库里运行一条命令，得到一份**诚实标注为 candidate 的**初始模型，
人只需审查、微调、确认边界，不必从零手敲 .c4。

证据分层红线（GLOSSARY / ADR-0001）：
- 输入只有 ``observed`` 事实：源码里真实存在的跨模块 import，由 drift_checker 确定性提取；
- 输出只能是 ``candidate`` 草稿，文件头部显式写明 ``requires human confirmation``；
- 目录结构模糊、没有跨模块依赖、没有被任何模块依赖的「孤岛」模块，都显式列入待确认事项，
  绝不为了让图好看而编造关系或边界。
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import quote

from archatlas.drift_checker.observed import (
    NON_BUSINESS_DIRS,
    ImportEvidence,
    extract_observed,
    list_source_files,
)

# NON_BUSINESS_DIRS 由 observed 层统一维护：init 与 check 必须使用同一套目录口径。

# 一个模块被不低于这个比例的业务模块依赖时，标注为 candidate: shared-foundation
SHARED_FOUNDATION_RATIO = 0.6

HEADER = """// ArchAtlas 候选模型草稿（由 `archatlas init` 从源码 import 事实生成）
//
// STATUS: CANDIDATE (generated from observed imports; requires human confirmation)
//
// 本文件的每一条关系都来自源码里真实存在的跨模块 import（evidence_layer: observed），
// 但「这些目录就是业务模块边界」只是 candidate 推断，不是 confirmed 架构。
// 请人工审查：模块划分是否合理、是否存在被 import 隐藏的真实边界、是否要拆分或合并。
// 待确认事项见文件末尾的 TODO 清单，或伴随的 candidate.json。
"""


@dataclass
class ModuleCandidate:
    name: str
    file_count: int
    source_files: list[str] = field(default_factory=list)
    sample_files: list[str] = field(default_factory=list)


@dataclass
class EdgeCandidate:
    source: str
    target: str
    evidence: list[ImportEvidence] = field(default_factory=list)

    @property
    def representative(self) -> ImportEvidence:
        return min(self.evidence, key=lambda item: (item.file, item.line))


@dataclass
class Draft:
    """一次扫描得到的候选结构；渲染前可被人工（或程序）审阅。"""

    repo: Path
    modules: list[ModuleCandidate]
    edges: list[EdgeCandidate]
    shared_foundations: list[str]
    islands: list[str]  # 既不依赖别人、也没人依赖的模块
    skipped_dirs: list[str]  # 被识别为非业务目录而跳过的一级目录
    notes: list[str]  # 待人工确认事项

    def to_json(self) -> dict[str, Any]:
        return {
            "repo": self.repo.as_posix(),
            "status": "candidate",
            "evidence_layer": "observed",
            "requires_human_confirmation": True,
            "modules": [
                {
                    "name": module.name,
                    "status": "candidate",
                    "evidence_layer": "observed",
                    "file_count": module.file_count,
                    "sample_files": module.sample_files,
                    "role_hint": "shared-foundation" if module.name in self.shared_foundations else None,
                }
                for module in self.modules
            ],
            "edges": [
                {
                    "source": edge.source,
                    "target": edge.target,
                    "status": "candidate",
                    "evidence_layer": "observed",
                    "evidence_count": len(edge.evidence),
                    "representative": {
                        "file": edge.representative.file,
                        "line": edge.representative.line,
                        "statement": edge.representative.statement,
                    },
                }
                for edge in self.edges
            ],
            "shared_foundations": self.shared_foundations,
            "islands": self.islands,
            "skipped_dirs": self.skipped_dirs,
            "needs_confirmation": self.notes,
        }


def scan(repo: Path) -> Draft:
    """确定性扫描：一级业务目录 = 候选模块；跨模块 import = 候选边。"""
    files = list_source_files(repo)
    top_dirs = {path.relative_to(repo).parts[0] for path in files if len(path.relative_to(repo).parts) > 1}
    skipped = sorted(name for name in top_dirs if name in NON_BUSINESS_DIRS)
    business = sorted(name for name in top_dirs if name not in NON_BUSINESS_DIRS)

    modules = []
    for name in business:
        module_files = sorted(path.relative_to(repo).as_posix() for path in files if path.relative_to(repo).parts[0] == name)
        modules.append(ModuleCandidate(name, len(module_files), module_files, module_files[:4]))

    graph = extract_observed(repo)
    business_set = set(business)
    edges = [
        EdgeCandidate(source, target, list(evidence))
        for (source, target), evidence in sorted(graph.edges.items())
        if source in business_set and target in business_set
    ]

    # 高入度公共基础模块：被 >= 60% 业务模块依赖（不含自己）
    dependents: dict[str, set[str]] = {name: set() for name in business}
    for edge in edges:
        dependents.setdefault(edge.target, set()).add(edge.source)
    foundations = sorted(
        name for name in business if business and len(dependents.get(name, set())) >= SHARED_FOUNDATION_RATIO * (len(business) - 1) and dependents.get(name)
    )

    connected = {name for edge in edges for name in (edge.source, edge.target)}
    islands = sorted(name for name in business if name not in connected)

    notes: list[str] = []
    if not business:
        notes.append("unknown: 没有识别到任何一级业务目录；请确认 --repo 指向的是源码根目录")
    if not edges:
        notes.append("unknown: no cross-module edges observed；没有观测到跨模块 import，模型只有模块、没有关系")
    for name in islands:
        notes.append(f"needs_confirmation: 模块 {name} 既不依赖其他模块、也没有被依赖（孤岛）；请确认它是否属于本系统、或是否通过回调 / 动态导入等本工具观测不到的方式交互")
    for name in foundations:
        notes.append(f"needs_confirmation: 模块 {name} 被 {len(dependents[name])} / {len(business) - 1} 个业务模块依赖，候选标注为 shared-foundation；请确认它确实是公共基础模块")
    notes.append("needs_confirmation: 模块边界按一级目录划分；若真实边界与目录不一致，请调整元素归属后再确认")
    if skipped:
        notes.append(f"info: 已跳过非业务目录 {', '.join(skipped)}")

    return Draft(repo, modules, edges, foundations, islands, skipped, notes)


# ---- LikeC4 渲染 ----


_DRIVE_PREFIX = re.compile(r"^[A-Za-z]:")


def _link_prefix(repo: Path, out: Path | None) -> str:
    """``link`` 相对 .c4 所在目录；换算出从该目录回到 --repo 的前缀。

    默认 ``<repo>/arch/model.c4`` → ``../``。同一盘符上 ``--out`` 在 repo 之外时，用规范化的
    相对路径。Windows 跨盘算不出相对路径时，改用 ``file:///`` URI：裸的 ``D:/...`` 会被
    LikeC4 1.61.1 报 ``Expecting URI_WITH_SCHEMA``。drift_checker 会把这种 file URI 解析回本地目录。
    """
    repo = repo.resolve()
    if out is None:
        return "../"
    base = out.resolve().parent
    try:
        relative = Path(os.path.relpath(repo, base)).as_posix()
    except ValueError:
        return _file_uri_prefix(repo)
    prefix = "" if relative == "." else relative.rstrip("/") + "/"
    if _DRIVE_PREFIX.match(prefix):
        return _file_uri_prefix(repo)
    return prefix


def _file_uri_prefix(repo: Path) -> str:
    """把仓库根写成带结尾斜杠的 ``file:`` URI，后面可以直接拼相对路径。"""
    uri = repo.resolve().as_uri()
    return uri if uri.endswith("/") else uri + "/"


def _link_value(prefix: str, target: str) -> str:
    """拼出 link 值。file URI 做百分号编码；普通路径含空白时用单引号包起来。"""
    if prefix.startswith("file:"):
        return prefix + quote(target, safe="/")
    value = f"{prefix}{target}"
    if any(char.isspace() for char in value):
        return "'" + value.replace("'", "\\'") + "'"
    return value


def render_c4(draft: Draft, app_name: str = "application", out: Path | None = None) -> str:
    """渲染为可被 drift_checker 解析、且对账零漂移的 LikeC4 草稿。

    每条 declared 关系都必须能在源码里找到对应的 observed import，所以这里为每条边
    生成恰好一条关系（端点用模块元素本身），并 link 到代表性证据文件。
    ``link`` 相对 .c4 文件所在目录：``out`` 不在 ``<repo>/arch/`` 下时按实际位置换算。
    """
    link_prefix = _link_prefix(draft.repo, out)
    lines = [HEADER.rstrip("\n"), ""]
    lines += [
        "specification {",
        "  element application // 整个系统",
        "  element module // 候选业务模块：按一级目录划分，需人工确认",
        "}",
        "",
        "model {",
        f"  application {app_name} 'Application' {{",
        "    description '由 archatlas init 生成的候选架构：模块 = 一级目录，关系 = 源码中观测到的跨模块 import'",
        "",
    ]
    for module in draft.modules:
        hint = " // candidate: shared-foundation（被多数业务模块依赖，请确认）" if module.name in draft.shared_foundations else ""
        lines.append(f"    module {module.name} '{module.name}' {{" + hint)
        # 模块元素自身的 link 指向一级目录：这是 drift_checker 判定「模块元素」的依据
        lines.append(f"      link {_link_value(link_prefix, module.name)}")
        for sample in module.sample_files:
            lines.append(f"      link {_link_value(link_prefix, sample)}")
        lines.append("    }")
        lines.append("")
    lines.append("    // ---- candidate 跨模块依赖：每条都来自 observed import，代表性证据见 link ----")
    for edge in draft.edges:
        representative = edge.representative
        lines.append(f"    {edge.source} -> {edge.target} 'imports ({len(edge.evidence)} evidence)' {{")
        lines.append(f"      link {_link_value(link_prefix, representative.file)}")
        lines.append("    }")
    lines += ["  }", "}", ""]
    lines += ["views {", "  view index {", "    title 'Candidate overview'", "    include *", f"    include {app_name}.*", "    autoLayout TopBottom", "  }", ""]
    for module in draft.modules:
        lines += [
            f"  view {module.name}_detail of {module.name} {{",
            f"    title '{module.name} drill-down'",
            "    include *",
            "    autoLayout LeftRight",
            "  }",
            "",
        ]
    lines += ["}", "", "// ---- TODO: 人工确认事项（needs_confirmation）----"]
    for note in draft.notes:
        lines.append(f"// {note}")
    lines.append("")
    return "\n".join(lines)
