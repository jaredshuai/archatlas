"""CLI 入口：``uv run python -m spikes.drift_checker --repo <源码目录> --model <model.c4>``。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .changes import ChangeSetError, changed_from_args, changed_since, plan_scope
from .model import ModelError, load_declared
from .observed import SourceError, extract_observed, list_source_files, source_inventory
from .report import full_scope, reconcile

EXIT_OK = 0  # 对账完成，没有漂移
EXIT_ERROR = 1  # 参数、模型、变更集或源码有问题，对账没有完成
EXIT_DRIFT = 2  # 对账完成，发现漂移


class _ArgumentParser(argparse.ArgumentParser):
    """参数错误时用 EXIT_ERROR 退出，避免和 argparse 默认的 2（这里表示漂移）混淆。"""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="spikes.drift_checker", description="把 LikeC4 模型声明的跨模块依赖与源码里观测到的 import 对账。")
    parser.add_argument("--repo", required=True, type=Path, help="源码根目录；它的一级目录就是模块")
    parser.add_argument("--model", required=True, type=Path, help="LikeC4 模型文件（.c4）")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="stdout 的输出格式，默认 markdown")
    incremental = parser.add_mutually_exclusive_group()
    incremental.add_argument(
        "--changed-since",
        metavar="GIT-REF",
        help="增量对账：只核验相对该 git 引用有变更的文件所在模块（--repo 须在 git 工作区内）",
    )
    incremental.add_argument(
        "--changed-files",
        nargs="+",
        metavar="PATH",
        help="增量对账：只核验这些变更文件所在模块；仍存在的按修改算，已不存在的按删除算",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        # Windows 控制台不一定是 UTF-8：无法编码的字符转义输出，而不是让程序崩溃
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        declared = load_declared(args.model, args.repo)
        files = list_source_files(args.repo)
        if args.changed_since is not None:
            changed = changed_since(args.repo, args.changed_since)
        elif args.changed_files is not None:
            changed = changed_from_args(args.repo, args.changed_files)
        else:
            changed = None
        if changed is None:
            scope = full_scope(declared.modules)
        else:
            scope = plan_scope(changed, args.model, args.repo, source_inventory(files, args.repo), declared.modules)
        observed = extract_observed(
            args.repo, source_modules=scope.checked_modules if scope.kind == "incremental" else None, files=files
        )
    except (OSError, UnicodeError, SyntaxError, ModelError, SourceError, ChangeSetError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    report = reconcile(args.repo.as_posix(), args.model.as_posix(), declared, observed, scope)
    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.to_markdown())
    return EXIT_DRIFT if report.has_drift else EXIT_OK
