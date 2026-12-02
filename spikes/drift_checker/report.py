"""对账：把 declared 与 observed 两个集合做差，并渲染成 JSON / Markdown 报告。"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .model import DeclaredGraph, DeclaredRef
from .observed import ImportEvidence, ObservedGraph


@dataclass(frozen=True)
class EdgeReport:
    """一条跨模块依赖的对账结果；declared / observed 至少有一侧非空。"""

    source: str
    target: str
    declared: tuple[DeclaredRef, ...] = ()
    observed: tuple[ImportEvidence, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": self.target,
            "declared": [
                {"source": ref.source, "target": ref.target, "title": ref.title, "line": ref.line}
                for ref in self.declared
            ],
            "observed": [
                {"file": ev.file, "line": ev.line, "statement": ev.statement, "imported": ev.imported}
                for ev in self.observed
            ],
        }


@dataclass(frozen=True)
class Report:
    """一次对账的完整结果。"""

    repo: str
    model: str
    modules: tuple[str, ...]
    matched: tuple[EdgeReport, ...]  # declared 与 observed 一致
    undeclared_dependency: tuple[EdgeReport, ...]  # 代码有、模型没声明：架构违规 / 漂移
    missing_in_code: tuple[EdgeReport, ...]  # 模型声明了、代码没有：图纸过时
    not_reconciled: tuple[Mapping[str, Any], ...]  # 不参与对账的关系及其原因

    @property
    def has_drift(self) -> bool:
        return bool(self.undeclared_dependency or self.missing_in_code)

    def summary(self) -> dict[str, int]:
        return {
            "declared": len(self.matched) + len(self.missing_in_code),
            "observed": len(self.matched) + len(self.undeclared_dependency),
            "matched": len(self.matched),
            "undeclared_dependency": len(self.undeclared_dependency),
            "missing_in_code": len(self.missing_in_code),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo": self.repo,
            "model": self.model,
            "modules": list(self.modules),
            "summary": self.summary(),
            "has_drift": self.has_drift,
            "matched": [edge.to_dict() for edge in self.matched],
            "undeclared_dependency": [edge.to_dict() for edge in self.undeclared_dependency],
            "missing_in_code": [edge.to_dict() for edge in self.missing_in_code],
            "not_reconciled": [dict(item) for item in self.not_reconciled],
        }

    def to_markdown(self) -> str:
        summary = self.summary()
        lines = [
            "# Drift report",
            "",
            f"- repo: `{self.repo}`",
            f"- model: `{self.model}`",
            f"- result: {'DRIFT' if self.has_drift else 'no drift'}",
            "- edges: " + ", ".join(f"{name} {count}" for name, count in summary.items()),
            "",
        ]
        sections = (
            ("matched", self.matched),
            ("undeclared_dependency", self.undeclared_dependency),
            ("missing_in_code", self.missing_in_code),
        )
        for name, edges in sections:
            lines.append(f"## {name} ({len(edges)})")
            lines.append("")
            for edge in edges:
                lines.append(f"### {edge.source} -> {edge.target}")
                for ref in edge.declared:
                    title = f" {ref.title!r}" if ref.title else ""
                    lines.append(f"- declared: `{ref.source} -> {ref.target}`{title} ({self.model}:{ref.line})")
                for evidence in edge.observed:
                    lines.append(f"- observed: `{evidence.file}:{evidence.line}` `{evidence.statement}`")
                lines.append("")
        if self.not_reconciled:
            lines.append(f"## not_reconciled ({len(self.not_reconciled)})")
            lines.append("")
            for item in self.not_reconciled:
                source, target = item["source"], item["target"]
                lines.append(f"- `{source} -> {target}` ({self.model}:{item['line']}): {item['reason']}")
            lines.append("")
        return "\n".join(lines)


def reconcile(
    repo: str,
    model: str,
    declared: DeclaredGraph,
    observed: ObservedGraph,
) -> Report:
    """逐条比较 (来源模块, 目标模块) 边：两边都有即 matched，只有一边即漂移。"""
    matched: list[EdgeReport] = []
    undeclared: list[EdgeReport] = []
    missing: list[EdgeReport] = []
    for key in sorted(set(declared.edges) | set(observed.edges)):
        declared_refs = declared.edges.get(key, ())
        observed_evidence = observed.edges.get(key, ())
        edge = EdgeReport(key[0], key[1], declared_refs, observed_evidence)
        if declared_refs and observed_evidence:
            matched.append(edge)
        elif observed_evidence:
            undeclared.append(edge)
        else:
            missing.append(edge)
    return Report(
        repo=repo,
        model=model,
        modules=declared.modules,
        matched=tuple(matched),
        undeclared_dependency=tuple(undeclared),
        missing_in_code=tuple(missing),
        not_reconciled=declared.not_reconciled,
    )
