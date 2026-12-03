"""CLI 入口与报告渲染：``uv run python -m spikes.identity --repo <path> --base <ref> --head <ref>``。"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from archatlas.identity.engine import Diff, diff_modules, propose
from archatlas.identity.model import MigrationProposal
from archatlas.identity.snapshot import GitError, list_files, rename_pairs, resolve_commit, snapshot_modules

EXIT_OK = 0
EXIT_ERROR = 1

KIND_LABEL = {
    "rename": "重命名",
    "move": "移动",
    "split": "拆分",
    "merge": "合并",
    "ambiguous": "不确定",
    "new_candidate": "新模块候选",
}


class _ArgumentParser(argparse.ArgumentParser):
    """参数错误时用 EXIT_ERROR 退出；argparse 默认的 2 在本仓约定里另有含义（drift_checker 用它表示漂移）。"""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="spikes.identity", description="对比两个 git 提交的模块快照，推导带证据的迁移提案（inferred，需人工确认）。")
    parser.add_argument("--repo", required=True, type=Path, help="git 仓库路径")
    parser.add_argument("--base", required=True, help="基线 ref（分支 / 标签 / SHA）")
    parser.add_argument("--head", required=True, help="对比 ref")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="输出格式，默认 markdown")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        report = analyse(args.repo, args.base, args.head)
    except GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.format == "json":
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(report.to_markdown())
    return EXIT_OK


class Report:
    """一次身份迁移分析的结果。"""

    def __init__(self, repo: Path, base: str, head: str, diff: "Diff", proposals: Sequence[MigrationProposal]) -> None:
        self.repo = repo.as_posix()
        self.base = base
        self.head = head
        self.diff = diff
        self.proposals = tuple(proposals)

    def summary(self) -> dict[str, Any]:
        counts: dict[str, int] = {}
        for proposal in self.proposals:
            counts[proposal.kind] = counts.get(proposal.kind, 0) + 1
        return {
            "removed_modules": list(self.diff.removed),
            "added_modules": list(self.diff.added),
            "persisted_modules": list(self.diff.persisted),
            "proposals": counts,
            "all_require_confirmation": all(proposal.status == "requires_confirmation" for proposal in self.proposals),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "repo": self.repo,
            "base": self.base,
            "head": self.head,
            "summary": self.summary(),
            "proposals": [proposal.to_dict() for proposal in self.proposals],
        }

    def to_markdown(self) -> str:
        summary = self.summary()
        lines = [
            "# Identity migration proposals",
            "",
            f"- repo: `{self.repo}`",
            f"- base: `{self.base}`  head: `{self.head}`",
            f"- modules: removed {len(self.diff.removed)}, added {len(self.diff.added)}, persisted {len(self.diff.persisted)}",
            f"- proposals: {', '.join(f'{KIND_LABEL.get(kind, kind)} {count}' for kind, count in sorted(summary['proposals'].items())) or 'none'}",
            "- all proposals are `inferred` and require human confirmation; none of them changes a `confirmed` identity",
            "",
        ]
        for proposal in self.proposals:
            lines.append(f"## {KIND_LABEL.get(proposal.kind, proposal.kind)} · {proposal.status}")
            lines.append("")
            arrow = " → ".join(filter(None, (" + ".join(proposal.source_modules) or "∅", " + ".join(proposal.target_modules) or "∅")))
            lines.append(f"- modules: `{arrow}`")
            lines.append(f"- reason: {proposal.reason}")
            for key, similarity in sorted(proposal.similarities.items()):
                lines.append(
                    f"- similarity {key[0]} → {key[1]}: score {similarity.score:.2f}"
                    f" (symbols {similarity.symbol_overlap:.2f}, paths {similarity.file_overlap:.2f}, git rename {similarity.git_rename_ratio:.2f})"
                )
            for item in proposal.evidence:
                lines.append(f"- evidence [{item.kind}]: {item.detail}")
            lines.append("")
        return "\n".join(lines)


def analyse(repo: Path, base: str, head: str) -> Report:
    base_commit = resolve_commit(repo, base)
    head_commit = resolve_commit(repo, head)
    base_files = list_files(repo, base_commit)
    head_files = list_files(repo, head_commit)
    base_snapshot = snapshot_modules(repo, base_commit, base_files)
    head_snapshot = snapshot_modules(repo, head_commit, head_files)
    renamed = rename_pairs(repo, base_commit, head_commit)
    diff = diff_modules(base_snapshot, head_snapshot, renamed)
    return Report(repo, base_commit, head_commit, diff, propose(diff))
