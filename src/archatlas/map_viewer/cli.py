"""CLI 入口：``uv run python -m spikes.map_viewer --repo <源码目录> --model <model.c4> --out <x.html>``。"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from archatlas.drift_checker.model import ModelError
from archatlas.drift_checker.observed import SourceError
from archatlas.map_viewer.generate import generate

EXIT_OK = 0
EXIT_ERROR = 1


class _ArgumentParser(argparse.ArgumentParser):
    """参数错误时用 EXIT_ERROR (1) 退出，与 README 退出码契约一致。"""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="spikes.map_viewer",
        description="把 LikeC4 模型 × 源码对账结果渲染成离线单文件 2D 交互活地图。",
    )
    parser.add_argument("--repo", required=True, type=Path, help="源码根目录；它的一级目录就是模块")
    parser.add_argument("--model", required=True, type=Path, help="LikeC4 模型文件（.c4）")
    parser.add_argument("--out", required=True, type=Path, help="输出 HTML 路径（建议写到 dist/ 或临时目录）")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        payload = generate(args.repo, args.model, args.out)
    except (OSError, UnicodeDecodeError, SyntaxError, ModelError, SourceError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    summary = payload["summary"]
    print(
        f"written: {args.out.as_posix()}  "
        f"modules={len(payload['modules'])}  matched={summary['matched']}  "
        f"undeclared={summary['undeclared_dependency']}  missing={summary['missing_in_code']}"
    )
    return EXIT_OK
