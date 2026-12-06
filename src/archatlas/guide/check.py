"""``archatlas guide-check``：核对行为视图契约（``flows`` 与 ``stateMachines``）。

这是 ``archatlas check`` 的同伴，但比它窄：``check`` 对账的是**模型与源码**，
``guide-check`` 对账的是**契约与模型**。两者分开，退出码口径才不会混：

- ``check``：0 无漂移 / 2 有漂移 / 1 出错；
- ``guide-check``：0 引用都在 / 2 有引用缺失 / 1 出错。

核对只读：它不写任何文件，只把结论打印出来。渲染薄导览壳时还会再核一次，
把 ``observedMatch`` 写进契约副本，让旁白栏能标出「代码实证」还是「概念流转」。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from archatlas.guide.behavior import BehaviorError, BehaviorReport, analyze_behavior

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DRIFT = 2


class _ArgumentParser(argparse.ArgumentParser):
    """参数错误时用 1 退出，避免和「发现漂移」的 2 混淆。"""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


import sys  # noqa: E402  - 放在类定义之后只是为了让上面的类引用顺序读起来顺


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="archatlas guide-check",
        description="核对 guide-manifest.json 里的业务流转与状态机是否还指得到模型里的元素。",
    )
    parser.add_argument("--model", required=True, type=Path, help="LikeC4 模型文件（.c4）")
    parser.add_argument(
        "--guide",
        type=Path,
        help="guide-manifest.json 路径；默认取 --model 同目录下的同名文件",
    )
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="输出格式")
    return parser


def resolve_guide_path(model: Path, guide: Path | None) -> Path:
    """契约文件位置。没显式给就用模型同目录的 ``guide-manifest.json``。"""
    if guide is not None:
        return guide
    directory = model if model.is_dir() else model.parent
    return directory / "guide-manifest.json"


def run_guide_check(model: Path, guide: Path | None, fmt: str) -> int:
    """执行核对并打印结论。返回进程退出码。"""
    guide_path = resolve_guide_path(model, guide)
    if not guide_path.is_file():
        print(f"error: 找不到契约文件：{guide_path.as_posix()}", file=sys.stderr)
        return EXIT_ERROR
    try:
        document = json.loads(guide_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"error: 读不出契约文件：{exc}", file=sys.stderr)
        return EXIT_ERROR
    if not isinstance(document, dict):
        print("error: 契约文件的顶层必须是对象", file=sys.stderr)
        return EXIT_ERROR
    try:
        report = analyze_behavior(document, model)
    except BehaviorError as exc:
        print(f"error: 行为视图契约不合法：{exc}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"error: 读不出模型：{exc}", file=sys.stderr)
        return EXIT_ERROR
    if fmt == "json":
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(to_markdown(report, guide_path))
    return EXIT_DRIFT if report.has_drift else EXIT_OK


def to_markdown(report: BehaviorReport, guide_path: Path) -> str:
    """把核对结论渲染成 Markdown。"""
    lines = [
        "# Behavior view check",
        "",
        f"- guide: `{guide_path.as_posix()}`",
        f"- result: {'DRIFT' if report.has_drift else 'no drift'}",
        f"- hard findings: {len(report.hard_findings)}",
        f"- findings: {len(report.findings)}",
        "",
    ]
    if report.findings:
        lines.append("## findings")
        lines.append("")
        for finding in report.findings:
            lines.append(f"- [{finding.kind}] {finding.message}")
        lines.append("")
    lines.append("## observedMatch")
    lines.append("")
    if not report.observed_match:
        lines.append("- 没有可比对的步骤。")
        lines.append("")
        return "\n".join(lines)
    for (flow_id, seq), match in sorted(report.observed_match.items()):
        lines.append(f"- {flow_id} #{seq}: {match}")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    return run_guide_check(args.model, args.guide, args.format)
