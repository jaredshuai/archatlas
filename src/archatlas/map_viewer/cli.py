"""CLI 入口：``uv run python -m spikes.map_viewer --repo <源码目录> --model <model.c4> --out <x.html>``。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from archatlas.drift_checker.model import ModelError
from archatlas.drift_checker.observed import SourceError
from archatlas.map_viewer.generate import generate
from archatlas.map_viewer.guide_render import compile_guide_html, resolve_package_manager
from archatlas.map_viewer.likec4_render import Likec4GateError, compile_single_file, resolve_likec4_invocation

EXIT_OK = 0
EXIT_ERROR = 1


class _ArgumentParser(argparse.ArgumentParser):
    """参数错误时用 EXIT_ERROR (1) 退出，与 README 退出码契约一致。"""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    """构造 map 命令行。``--renderer`` 默认 legacy，避免没装 Node 时改变 v0.1 的行为。"""
    parser = _ArgumentParser(
        prog="spikes.map_viewer",
        description="把 LikeC4 模型 × 源码对账结果渲染成离线单文件 2D 交互活地图。",
    )
    parser.add_argument("--repo", required=True, type=Path, help="源码根目录；它的一级目录就是模块")
    parser.add_argument("--model", required=True, type=Path, help="LikeC4 模型文件（.c4）")
    parser.add_argument("--out", required=True, type=Path, help="输出 HTML 路径（建议写到 dist/ 或临时目录）")
    parser.add_argument(
        "--renderer",
        choices=("auto", "likec4", "legacy", "guide"),
        default="legacy",
        help=(
            "legacy = 零 Node 轻量离线 HTML；"
            "likec4 = 官方原生单文件 HTML；"
            "guide = 官方 ReactLikeC4 + 左图右旁白薄导览壳单文件 HTML；"
            "auto 在缺少 CLI 时回退 legacy"
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """按 ``--renderer`` 生成 HTML。likec4 门禁失败返回 1，不把未通过审计的文件写成成功。"""
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    renderer = _select_renderer(args.renderer)
    if renderer is None:
        return EXIT_ERROR
    if renderer == "legacy":
        return _render_legacy(args.repo, args.model, args.out)
    if renderer == "guide":
        return _render_guide(args.model, args.out)
    return _render_likec4(args.model, args.out)


def _select_renderer(requested: str) -> str | None:
    """把 auto 落实成 likec4 或 legacy。显式 likec4 / guide 但本机没有工具链时返回 None。

    ``auto`` 不会选 guide：薄壳比官方单文件更重，缺少工具时仍回退到 v0.1 的 legacy。
    """
    if requested == "legacy":
        return "legacy"
    if requested == "guide":
        if resolve_likec4_invocation() is None or resolve_package_manager() is None:
            print("error: 未找到 pnpm/npm 或 likec4，无法使用 --renderer guide", file=sys.stderr)
            return None
        return "guide"
    if resolve_likec4_invocation() is None:
        if requested == "auto":
            print(
                "warning: 未找到 npx 或 likec4，无法调用 LikeC4 1.61.1，已回退到 legacy 离线地图。",
                file=sys.stderr,
            )
            return "legacy"
        print("error: 未找到 npx 或 likec4，无法使用 --renderer likec4", file=sys.stderr)
        return None
    return "likec4"


def _render_legacy(repo: Path, model: Path, out: Path) -> int:
    """走 v0.1 的离线 HTML 生成器。"""
    try:
        payload = generate(repo, model, out)
    except (OSError, UnicodeDecodeError, SyntaxError, ModelError, SourceError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    summary = payload["summary"]
    print(
        f"written: {out.as_posix()}  "
        f"modules={len(payload['modules'])}  matched={summary['matched']}  "
        f"undeclared={summary['undeclared_dependency']}  missing={summary['missing_in_code']}"
    )
    return EXIT_OK


def _render_likec4(model: Path, out: Path) -> int:
    """调用官方 LikeC4，失败时把结构化诊断打到 stderr。"""
    try:
        compile_single_file(model, out)
    except Likec4GateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print(json.dumps(exc.report, ensure_ascii=False), file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(f"written: {out.as_posix()}  renderer=likec4")
    return EXIT_OK


def _render_guide(model: Path, out: Path) -> int:
    """编译 ReactLikeC4 薄导览壳。离线审计失败时不把 HTML 写成成功。"""
    try:
        compile_guide_html(model, out)
    except Likec4GateError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print(json.dumps(exc.report, ensure_ascii=False), file=sys.stderr)
        return EXIT_ERROR
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(f"written: {out.as_posix()}  renderer=guide")
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
