"""评测引擎入口：``uv run archatlas benchmark``。安装 wheel 后用 ``--fixtures`` 指定公开夹具目录。"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from archatlas.benchmark.strategies import AtlasQueries, NaiveScanner
from archatlas.benchmark.tasks import Task, build_tasks

def _repo_root() -> Path:
    """向上找到含 examples/ 与 pyproject.toml 的仓库根。"""
    for candidate in Path(__file__).resolve().parents:
        if (candidate / "examples").is_dir() and (candidate / "pyproject.toml").is_file():
            return candidate
    raise RuntimeError("无法定位仓库根：请通过 --fixtures 指定公开夹具目录")


EXIT_OK = 0
EXIT_ERROR = 1

# 保留源码树下的兼容常量；安装 wheel 后请通过 --fixtures 显式提供夹具目录。
EXAMPLES = Path(__file__).resolve().parents[3] / "examples"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="spikes.benchmark", description="Agent A/B 对照评测：裸扫描 vs Atlas 只读查询，离线确定性模拟。")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="输出格式，默认 markdown")
    parser.add_argument("--scratch", type=Path, default=None, help="任务 5 / 6 的临时副本目录；默认用系统临时目录并在结束后删除")
    parser.add_argument("--fixtures", type=Path, default=None, help="公开夹具目录；安装 wheel 后必须显式提供")
    return parser


def run_all(scratch: Path, examples: Path | None = None) -> dict[str, Any]:
    """对全部任务跑 A / B 两组，返回结构化结果。"""
    if examples is None:
        examples = _repo_root() / "examples"
    tasks = build_tasks(examples, scratch)
    rows: list[dict[str, Any]] = []
    for task in tasks:
        a = NaiveScanner(task.fixture.repo).run(task)
        b = AtlasQueries(task.fixture.repo, task.fixture.model).run(task)
        rows.append(
            {
                "fixture": task.fixture.name,
                "task": task.id,
                "title": task.title,
                "drift_task": task.drift_task,
                "expected": task.expected,
                "A": {"correct": a.correct, "files_read": a.files_read, "chars_read": a.chars_read, "calls": a.calls, "note": a.note},
                "B": {"correct": b.correct, "files_read": b.files_read, "chars_read": b.chars_read, "calls": b.calls, "note": b.note},
            }
        )
    return {"tasks": len(tasks), "rows": rows, "summary": summarize(rows)}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def group(selected: list[dict[str, Any]], key: str) -> dict[str, Any]:
        n = max(len(selected), 1)
        return {
            "accuracy": round(sum(1 for row in selected if row[key]["correct"]) / len(selected), 4) if selected else None,
            "files_read_total": sum(row[key]["files_read"] for row in selected),
            "chars_read_total": sum(row[key]["chars_read"] for row in selected),
            "calls_total": sum(row[key]["calls"] for row in selected),
            "chars_read_max": max((row[key]["chars_read"] for row in selected), default=0),
            "_n": n,
        }

    all_rows = rows
    drift = [row for row in rows if row["drift_task"]]
    non_drift = [row for row in rows if not row["drift_task"]]
    summary = {
        "all": {"A": group(all_rows, "A"), "B": group(all_rows, "B")},
        "drift": {"A": group(drift, "A"), "B": group(drift, "B")},
        "non_drift": {"A": group(non_drift, "A"), "B": group(non_drift, "B")},
    }
    for bucket in summary.values():
        for key in ("A", "B"):
            bucket[key].pop("_n", None)
    return summary


def to_markdown(result: dict[str, Any]) -> str:
    lines = [
        "# Agent A/B 对照评测：裸扫描 vs Atlas 查询",
        "",
        "> 离线确定性模拟，不是真实 LLM 实测。A 组 = 无地图时按目录遍历源码并正则搜索；B 组 = 通过 MCP 只读工具查询已建好的图谱。",
        "> B 组的准确与便宜以「地图已建好」为前提；建图成本不计入 B 组。详见 README。",
        "",
        f"任务数：{result['tasks']}（每个夹具 6 类 × 2 个夹具）",
        "",
        "## 总览",
        "",
        "| 指标 | A · 裸扫描 | B · Atlas 查询 |",
        "|---|---:|---:|",
    ]
    all_a, all_b = result["summary"]["all"]["A"], result["summary"]["all"]["B"]
    lines += [
        f"| 准确率（全部任务） | {_pct(all_a['accuracy'])} | {_pct(all_b['accuracy'])} |",
        f"| 读取文件总数 | {all_a['files_read_total']} | {all_b['files_read_total']} |",
        f"| 读取字符总数 | {all_a['chars_read_total']:,} | {all_b['chars_read_total']:,} |",
        f"| 单任务最大读取字符 | {all_a['chars_read_max']:,} | {all_b['chars_read_max']:,} |",
        f"| 工具调用次数 | — | {all_b['calls_total']} |",
        "",
        "## 漂移检出任务（任务 5、6）",
        "",
        "| 指标 | A · 裸扫描 | B · Atlas 查询 |",
        "|---|---:|---:|",
    ]
    drift_a, drift_b = result["summary"]["drift"]["A"], result["summary"]["drift"]["B"]
    lines += [
        f"| 准确率 | {_pct(drift_a['accuracy'])} | {_pct(drift_b['accuracy'])} |",
        f"| 读取字符总数 | {drift_a['chars_read_total']:,} | {drift_b['chars_read_total']:,} |",
        "",
        "## 逐任务明细",
        "",
        "| 夹具 | 任务 | A 正确 | B 正确 | A 文件 | A 字符 | B 调用 | B 字符 | B 备注 |",
        "|---|---|:-:|:-:|---:|---:|---:|---:|---|",
    ]
    for row in result["rows"]:
        lines.append(
            f"| {row['fixture']} | {row['task']} · {row['title']} | {'✓' if row['A']['correct'] else '✗'} | {'✓' if row['B']['correct'] else '✗'} | "
            f"{row['A']['files_read']} | {row['A']['chars_read']:,} | {row['B']['calls']} | {row['B']['chars_read']:,} | {row['B']['note'] or ''} |"
        )
    lines += ["", "## A 组为什么错", ""]
    for row in result["rows"]:
        if not row["A"]["correct"]:
            lines.append(f"- **{row['fixture']} / {row['task']}**：{row['A']['note'] or '答案不完整'}")
    lines.append("")
    return "\n".join(lines)


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value:.0%}"


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        examples = args.fixtures.resolve() if args.fixtures is not None else _repo_root() / "examples"
        if not examples.is_dir():
            raise RuntimeError(f"夹具目录不存在：{examples}")
        if args.scratch is not None:
            args.scratch.mkdir(parents=True, exist_ok=True)
            result = run_all(args.scratch, examples)
        else:
            with tempfile.TemporaryDirectory(prefix="atlas-benchmark-") as scratch:
                result = run_all(Path(scratch), examples)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(to_markdown(result))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
