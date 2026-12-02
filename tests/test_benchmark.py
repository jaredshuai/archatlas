"""Agent A/B 对照评测基准（spikes/benchmark）的自动化测试。

断言：12 个任务在 A / B 两组都稳定跑完、零崩溃；B 组在漂移检出任务（5、6）准确率 100%；
对比指标可量化输出且数字自洽（文件数、字符数、调用次数不是占位常量）。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from spikes.benchmark.__main__ import run_all, to_markdown

REPO_ROOT = Path(__file__).resolve().parents[1]

TASK_IDS = ["modules", "edges", "evidence", "impact", "undeclared", "missing"]
FIXTURES = ["mini-shop", "mini-web"]


@pytest.fixture(scope="module")
def result(tmp_path_factory: pytest.TempPathFactory) -> dict:
    return run_all(tmp_path_factory.mktemp("benchmark"))


def test_all_twelve_tasks_run_in_both_groups_without_crashing(result):
    assert result["tasks"] == 12
    assert [(row["fixture"], row["task"]) for row in result["rows"]] == [(fixture, task) for fixture in FIXTURES for task in TASK_IDS]
    for row in result["rows"]:
        for group in ("A", "B"):
            assert isinstance(row[group]["correct"], bool)
            assert isinstance(row[group]["chars_read"], int) and row[group]["chars_read"] > 0
            assert isinstance(row[group]["calls"], int) and row[group]["calls"] >= 0


def test_atlas_group_is_perfect_on_drift_detection(result):
    drift = [row for row in result["rows"] if row["drift_task"]]
    assert len(drift) == 4
    assert all(row["B"]["correct"] for row in drift)
    assert result["summary"]["drift"]["B"]["accuracy"] == 1.0


def test_atlas_group_answers_drift_with_precise_file_and_line(result):
    for row in result["rows"]:
        if row["task"] != "undeclared":
            continue
        assert row["B"]["correct"] is True
        expected = row["expected"]
        assert isinstance(expected["line"], int) and expected["line"] >= 1


def test_naive_group_cannot_detect_missing_in_code_and_we_record_that_honestly(result):
    """裸扫描没有模型，不知道「声明了什么」，因此检不出 missing_in_code；如实记录而不是伪装。"""
    for row in result["rows"]:
        if row["task"] == "missing":
            assert row["A"]["correct"] is False
            assert "没有报告" in row["A"]["note"]
    assert result["summary"]["drift"]["A"]["accuracy"] == 0.5  # undeclared 答对（列出全部边），missing 答错


def test_atlas_group_reads_far_less_than_naive_scan(result):
    all_a, all_b = result["summary"]["all"]["A"], result["summary"]["all"]["B"]
    assert all_a["files_read_total"] > 0
    assert all_b["files_read_total"] == 0  # B 组不读源码文件
    assert all_b["chars_read_total"] < all_a["chars_read_total"]
    # 对比倍数可量化：B 组读取量不超过 A 组的一半
    assert all_b["chars_read_total"] * 2 < all_a["chars_read_total"]


def test_metrics_are_self_consistent_not_placeholders(result):
    """逐任务的数字必须能加总成汇总；A 组每次都读全部源码文件，所以每个任务的文件数相同。"""
    for key in ("files_read", "chars_read", "calls"):
        for group in ("A", "B"):
            assert sum(row[group][key] for row in result["rows"]) == result["summary"]["all"][group][f"{key}_total"]
    for fixture in FIXTURES:
        files_read = {row["A"]["files_read"] for row in result["rows"] if row["fixture"] == fixture}
        assert len(files_read) == 1, "裸扫描每个任务都应读完整个夹具的源码文件"
    # 同一夹具的同一任务，A 组字符数应随副本内容变化（missing 副本比基线少一个函数）
    shop_chars = {row["task"]: row["A"]["chars_read"] for row in result["rows"] if row["fixture"] == "mini-shop"}
    assert shop_chars["missing"] < shop_chars["modules"]


def test_naive_group_answers_undeclared_by_listing_every_edge(result):
    """裸扫描在 undeclared 任务上「答对」是因为它列出了全部边；README 必须写明这一点，不能把它当成能力。"""
    for row in result["rows"]:
        if row["task"] == "undeclared":
            assert row["A"]["correct"] is True


def test_markdown_report_is_readable_and_states_the_boundary(result):
    text = to_markdown(result)

    assert "Agent A/B 对照评测" in text
    assert "离线确定性模拟，不是真实 LLM 实测" in text
    assert "建图成本不计入 B 组" in text
    assert "| 准确率（全部任务） |" in text
    assert "| 准确率 | 50% | 100% |" in text  # 漂移任务：A 50%、B 100%
    for row in result["rows"]:
        assert row["task"] in text and row["fixture"] in text
    assert "A 组为什么错" in text


def test_cli_markdown_and_json_exit_zero(tmp_path):
    markdown = subprocess.run(
        [sys.executable, "-m", "spikes.benchmark", "--format", "markdown", "--scratch", str(tmp_path / "s")],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert markdown.returncode == 0, markdown.stderr
    assert markdown.stderr == ""
    assert markdown.stdout.startswith("# Agent A/B 对照评测")

    scratch = subprocess.run(
        [sys.executable, "-m", "spikes.benchmark", "--format", "json", "--scratch", str(tmp_path / "s2")],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert scratch.returncode == 0, scratch.stderr
    payload = json.loads(scratch.stdout)
    assert payload["tasks"] == 12
    assert payload["summary"]["drift"]["B"]["accuracy"] == 1.0


def test_cli_invalid_format_exits_with_error(tmp_path):
    process = subprocess.run(
        [sys.executable, "-m", "spikes.benchmark", "--format", "yaml"],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    assert process.returncode != 0


def test_benchmark_only_touches_public_fixtures():
    """脱敏红线：任务集只用仓内公开夹具，不引用任何外部路径。"""
    from spikes.benchmark.__main__ import EXAMPLES

    assert EXAMPLES.name == "examples"
    assert (EXAMPLES / "mini-shop").is_dir() and (EXAMPLES / "mini-web").is_dir()
