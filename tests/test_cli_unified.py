"""统一 CLI（``uv run archatlas``）的端到端测试。

通过子进程真实调用可执行入口，覆盖 --help / --version 与 6 个子命令的退出码；
并验证 ``python -m spikes.*`` 兼容入口与统一 CLI 结论一致。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"
MODEL = FIXTURE / "arch" / "model.c4"

# 与 pyproject.toml 的 [project].version 保持一致
EXPECTED_VERSION = "0.1.0"


def archatlas(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["archatlas", *args], cwd=REPO_ROOT, input=stdin, capture_output=True, text=True, encoding="utf-8", check=False
    )


# ---- 顶层 ----


def test_help_lists_all_six_subcommands():
    process = archatlas("--help")

    assert process.returncode == 0
    for command in ("check", "init", "map", "migrate", "mcp", "benchmark"):
        assert command in process.stdout


def test_version_prints_project_version():
    process = archatlas("--version")

    assert process.returncode == 0
    assert process.stdout.strip() == f"archatlas {EXPECTED_VERSION}"


def test_python_api_exposes_same_version():
    from archatlas import __version__

    assert __version__ == EXPECTED_VERSION
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert f'version = "{EXPECTED_VERSION}"' in pyproject


def test_no_subcommand_prints_help_and_exits_nonzero():
    process = archatlas()

    assert process.returncode == 1
    assert "usage: archatlas" in process.stdout + process.stderr


def test_unknown_subcommand_exits_with_error():
    process = archatlas("no-such-command")

    assert process.returncode == 1


# ---- check ----


def test_check_clean_baseline_exits_zero_with_json_summary():
    process = archatlas("check", "--repo", str(FIXTURE), "--model", str(MODEL), "--format", "json")

    assert process.returncode == 0
    report = json.loads(process.stdout)
    assert report["has_drift"] is False
    assert report["summary"]["matched"] == 8
    assert report["modules"] == ["inventory", "notifications", "orders", "payments", "shared"]


def test_check_drift_exits_two(tmp_path):
    repo = tmp_path / "mini-shop"
    shutil.copytree(FIXTURE, repo, ignore=shutil.ignore_patterns("__pycache__"))
    target = repo / "inventory" / "stock.py"
    target.write_text(target.read_text(encoding="utf-8") + "\nfrom payments.gateway import PaymentGateway\n", encoding="utf-8")

    process = archatlas("check", "--repo", str(repo), "--model", str(repo / "arch" / "model.c4"), "--format", "json")

    assert process.returncode == 2
    report = json.loads(process.stdout)
    assert [(edge["source"], edge["target"]) for edge in report["undeclared_dependency"]] == [("inventory", "payments")]


def test_check_error_exits_one():
    process = archatlas("check", "--repo", str(FIXTURE), "--model", "does/not/exist.c4")

    assert process.returncode == 1
    assert process.stdout == ""
    assert "error:" in process.stderr


def test_check_markdown_is_default_and_changed_files_selects_scope(tmp_path):
    repo = tmp_path / "mini-shop"
    shutil.copytree(FIXTURE, repo, ignore=shutil.ignore_patterns("__pycache__"))
    target = repo / "shared" / "ids.py"
    target.write_text(target.read_text(encoding="utf-8") + "\n# quiet change\n", encoding="utf-8")

    process = archatlas("check", "--repo", str(repo), "--model", str(repo / "arch" / "model.c4"), "--changed-files", str(target), "--format", "json")

    assert process.returncode == 0
    report = json.loads(process.stdout)
    assert report["scope"] == "incremental"
    assert report["checked_modules"] == ["shared"]


# ---- init ----


def test_init_generates_candidate_draft_through_unified_cli(tmp_path):
    repo = tmp_path / "mini-shop"
    shutil.copytree(FIXTURE, repo, ignore=shutil.ignore_patterns("arch", "__pycache__"))
    out = repo / "arch" / "model.c4"
    report = tmp_path / "candidate.json"

    process = archatlas("init", "--repo", str(repo), "--out", str(out), "--report", str(report))

    assert process.returncode == 0, process.stderr
    assert "self_check=no drift" in process.stdout
    assert "STATUS: CANDIDATE" in out.read_text(encoding="utf-8")
    candidate = json.loads(report.read_text(encoding="utf-8"))
    assert candidate["status"] == "candidate"
    assert candidate["requires_human_confirmation"] is True


# ---- map ----


def test_map_writes_offline_html(tmp_path):
    out = tmp_path / "map.html"

    process = archatlas("map", "--repo", str(FIXTURE), "--model", str(MODEL), "--out", str(out))

    assert process.returncode == 0
    assert out.is_file() and out.stat().st_size > 10_000
    assert "http://" not in out.read_text(encoding="utf-8").replace("http://www.w3.org/2000/svg", "")


def test_map_error_exits_one(tmp_path):
    process = archatlas("map", "--repo", str(FIXTURE), "--model", "nope.c4", "--out", str(tmp_path / "x.html"))

    assert process.returncode == 1


# ---- migrate ----


def test_migrate_no_change_exits_zero_with_no_proposals():
    process = archatlas("migrate", "--repo", str(REPO_ROOT), "--base", "HEAD", "--head", "HEAD", "--format", "json")

    assert process.returncode == 0
    report = json.loads(process.stdout)
    assert report["proposals"] == []
    assert report["summary"]["removed_modules"] == []


def test_migrate_unknown_ref_exits_one():
    process = archatlas("migrate", "--repo", str(REPO_ROOT), "--base", "no-such-ref", "--head", "HEAD")

    assert process.returncode == 1
    assert "error:" in process.stderr


# ---- mcp ----


def test_mcp_serves_initialize_and_tools_list_over_stdio():
    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    stdin = "\n".join(json.dumps(request) for request in requests) + "\n"

    process = archatlas("mcp", stdin=stdin)

    assert process.returncode == 0
    messages = [json.loads(line) for line in process.stdout.splitlines()]
    assert messages[0]["result"]["serverInfo"]["name"] == "archatlas-mcp"
    assert [tool["name"] for tool in messages[1]["result"]["tools"]] == [
        "get_architecture_overview",
        "get_module_context",
        "check_drift",
    ]


# ---- benchmark ----


def test_benchmark_markdown_exits_zero(tmp_path):
    process = archatlas("benchmark", "--scratch", str(tmp_path / "s"))

    assert process.returncode == 0, process.stderr
    assert process.stdout.startswith("# Agent A/B 对照评测")


def test_benchmark_json_reports_twelve_tasks(tmp_path):
    process = archatlas("benchmark", "--format", "json", "--scratch", str(tmp_path / "s"))

    assert process.returncode == 0
    report = json.loads(process.stdout)
    assert report["tasks"] == 12
    assert report["summary"]["drift"]["B"]["accuracy"] == 1.0


# ---- 向后兼容：spikes.* 入口与统一 CLI 结论一致 ----


@pytest.mark.parametrize(
    ("module", "args"),
    [
        ("spikes.drift_checker", ["--repo", str(FIXTURE), "--model", str(MODEL), "--format", "json"]),
        ("spikes.identity", ["--repo", str(REPO_ROOT), "--base", "HEAD", "--head", "HEAD", "--format", "json"]),
    ],
)
def test_legacy_python_m_entry_points_still_work(module, args):
    process = subprocess.run(
        [sys.executable, "-m", module, *args], cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", check=False
    )

    assert process.returncode == 0, process.stderr
    json.loads(process.stdout)  # 输出仍是合法 JSON


def test_legacy_import_paths_re_export_implementation():
    from archatlas.drift_checker import observed as new_observed
    from spikes.drift_checker import observed as legacy_observed

    assert legacy_observed.extract_observed is new_observed.extract_observed
    from archatlas.atlas_mcp import server as new_server
    from spikes.atlas_mcp import server as legacy_server

    assert legacy_server.handle_message is new_server.handle_message


def test_spikes_compat_layer_is_thin_not_a_copy():
    """兼容层只能 re-export，不能复制实现：每个文件都不应超过几行。"""
    spikes = REPO_ROOT / "spikes"
    for path in spikes.rglob("*.py"):
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.strip().startswith(("#", '"""'))]
        assert len(lines) <= 4, f"{path.relative_to(REPO_ROOT)} 看起来不像薄兼容层（{len(lines)} 行有效代码）"
