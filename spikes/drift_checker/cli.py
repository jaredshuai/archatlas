"""CLI 入口：``uv run python -m spikes.drift_checker --repo <源码目录> --model <model.c4>``。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .model import ModelError, load_declared
from .observed import extract_observed
from .report import reconcile

EXIT_OK = 0  # 对账完成，没有漂移
EXIT_ERROR = 1  # 参数、模型或源码有问题，对账没有完成
EXIT_DRIFT = 2  # 对账完成，发现漂移


class _ArgumentParser(argparse.ArgumentParser):
    """参数错误时用 EXIT_ERROR 退出，避免和 argparse 默认的 2（这里表示漂移）混淆。"""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="spikes.drift_checker", description="把 LikeC4 模型声明的跨模块依赖与源码 AST 观测到的 import 对账。")
    parser.add_argument("--repo", required=True, type=Path, help="源码根目录；它的一级目录就是模块")
    parser.add_argument("--model", required=True, type=Path, help="LikeC4 模型文件（.c4）")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="stdout 的输出格式，默认 markdown")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        # Windows 控制台不一定是 UTF-8：无法编码的字符转义输出，而不是让程序崩溃
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        declared = load_declared(args.model, args.repo)
        observed = extract_observed(args.repo)
    except (OSError, SyntaxError, ModelError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    report = reconcile(args.repo.as_posix(), args.model.as_posix(), declared, observed)
    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.to_markdown())
    return EXIT_DRIFT if report.has_drift else EXIT_OK
