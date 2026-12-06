"""候选模型生成器（spikes/init_gen）的自动化测试。

断言：三个夹具生成的 .c4 立即可被 drift_checker 解析且零漂移；头部含 CANDIDATE 标记；
默认不覆盖已有文件、--force 才覆盖；空目录 / 单模块 / 孤岛模块诚实标出 unknown 而不瞎编。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = REPO_ROOT / "examples"
FIXTURES = [name for name in ("mini-shop", "mini-web", "mini-billing") if (EXAMPLES / name).is_dir()]


def init(repo: Path, out: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "spikes.init_gen", "--repo", str(repo), "--out", str(out), *extra],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )


def check(repo: Path, model: Path) -> tuple[int, dict]:
    process = subprocess.run(
        [sys.executable, "-m", "spikes.drift_checker", "--repo", str(repo), "--model", str(model), "--format", "json"],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    return process.returncode, json.loads(process.stdout) if process.stdout else {}


def copy_fixture(tmp_path: Path, name: str) -> Path:
    """复制夹具但不带 arch/：模拟一个还没有模型的陌生仓库。"""
    repo = tmp_path / name
    shutil.copytree(EXAMPLES / name, repo, ignore=shutil.ignore_patterns("arch", "__pycache__"))
    return repo


# ---- 1. 生成的草稿立即可解析且零漂移 ----


@pytest.mark.parametrize("name", FIXTURES)
def test_generated_draft_parses_and_reconciles_with_zero_drift(tmp_path, name):
    repo = copy_fixture(tmp_path, name)
    out = repo / "arch" / "model.c4"

    process = init(repo, out, "--report", str(tmp_path / "candidate.json"))

    assert process.returncode == 0, process.stderr
    assert "self_check=no drift" in process.stdout
    code, report = check(repo, out)
    assert code == 0
    assert report["has_drift"] is False
    assert report["summary"]["undeclared_dependency"] == 0
    assert report["summary"]["missing_in_code"] == 0
    # 每条 declared 边都有 observed 证据：generated == observed
    assert report["summary"]["declared"] == report["summary"]["observed"] == report["summary"]["matched"]


def test_generated_edges_carry_representative_file_line_evidence(tmp_path):
    repo = copy_fixture(tmp_path, "mini-shop")
    init(repo, repo / "arch" / "model.c4", "--report", str(tmp_path / "candidate.json"))
    candidate = json.loads((tmp_path / "candidate.json").read_text(encoding="utf-8"))

    edge = next(item for item in candidate["edges"] if (item["source"], item["target"]) == ("orders", "payments"))
    assert edge["evidence_layer"] == "observed"
    assert edge["status"] == "candidate"
    assert edge["representative"] == {"file": "orders/service.py", "line": 4, "statement": "from payments.gateway import PaymentGateway"}


# ---- 2. 头部显式标注 candidate ----


def test_header_declares_candidate_status_and_every_item_is_marked(tmp_path):
    repo = copy_fixture(tmp_path, "mini-shop")
    out = repo / "arch" / "model.c4"
    init(repo, out, "--report", str(tmp_path / "candidate.json"))

    text = out.read_text(encoding="utf-8")
    assert "STATUS: CANDIDATE" in text
    assert "requires human confirmation" in text
    assert "not confirmed" in text.lower() or "不是 confirmed" in text
    candidate = json.loads((tmp_path / "candidate.json").read_text(encoding="utf-8"))
    assert candidate["status"] == "candidate"
    assert candidate["evidence_layer"] == "observed"
    assert candidate["requires_human_confirmation"] is True
    assert all(module["status"] == "candidate" and module["evidence_layer"] == "observed" for module in candidate["modules"])
    # 红线：候选清单里任何地方都不应出现 confirmed 作为状态值
    assert "confirmed" not in {module["status"] for module in candidate["modules"]}
    assert "confirmed" not in {edge["status"] for edge in candidate["edges"]}


# ---- 3. 默认不覆盖，--force 才覆盖 ----


def test_existing_out_is_not_overwritten_without_force(tmp_path):
    repo = copy_fixture(tmp_path, "mini-shop")
    out = repo / "arch" / "model.c4"
    out.parent.mkdir(parents=True)
    out.write_text("// 人工已确认的图纸\n", encoding="utf-8")

    process = init(repo, out)

    assert process.returncode == 1
    assert "--force" in process.stderr
    assert out.read_text(encoding="utf-8") == "// 人工已确认的图纸\n"


def test_force_overwrites_existing_out(tmp_path):
    repo = copy_fixture(tmp_path, "mini-shop")
    out = repo / "arch" / "model.c4"
    out.parent.mkdir(parents=True)
    out.write_text("// 旧内容\n", encoding="utf-8")

    process = init(repo, out, "--force")

    assert process.returncode == 0, process.stderr
    assert "STATUS: CANDIDATE" in out.read_text(encoding="utf-8")


# ---- 4. 诚实标注模糊区域，不崩溃不瞎编 ----


def test_empty_directory_reports_unknown_without_inventing_modules(tmp_path):
    repo = tmp_path / "empty"
    repo.mkdir()

    process = init(repo, tmp_path / "model.c4", "--report", str(tmp_path / "candidate.json"))

    # 空仓库生成的模型没有任何模块可绑定，自检必然 PARSE_ERROR：必须如实返回非零，而不是静默成功
    assert process.returncode == 1
    assert "PARSE_ERROR" in process.stdout
    candidate = json.loads((tmp_path / "candidate.json").read_text(encoding="utf-8"))
    assert candidate["modules"] == []
    assert candidate["edges"] == []
    assert any("unknown" in note for note in candidate["needs_confirmation"])
    assert "no cross-module edges observed" in " ".join(candidate["needs_confirmation"])
    text = (tmp_path / "model.c4").read_text(encoding="utf-8")
    assert "STATUS: CANDIDATE" in text


def test_single_module_reports_no_cross_module_edges(tmp_path):
    repo = tmp_path / "solo"
    (repo / "billing").mkdir(parents=True)
    (repo / "billing" / "api.py").write_text("class Api:\n    pass\n", encoding="utf-8")

    process = init(repo, tmp_path / "model.c4", "--report", str(tmp_path / "candidate.json"))

    assert process.returncode == 0, process.stderr
    candidate = json.loads((tmp_path / "candidate.json").read_text(encoding="utf-8"))
    assert [module["name"] for module in candidate["modules"]] == ["billing"]
    assert candidate["edges"] == []
    assert candidate["islands"] == ["billing"]
    assert any("孤岛" in note for note in candidate["needs_confirmation"])
    assert any("no cross-module edges observed" in note for note in candidate["needs_confirmation"])


def test_island_module_is_flagged_not_wired_to_others_by_guessing(tmp_path):
    """一个与其他模块毫无 import 往来的模块：必须标为孤岛，而不是被猜一条边连上。"""
    repo = tmp_path / "islands"
    (repo / "orders").mkdir(parents=True)
    (repo / "shared").mkdir(parents=True)
    (repo / "billing").mkdir(parents=True)
    (repo / "orders" / "api.py").write_text("from shared.ids import new_id\n", encoding="utf-8")
    (repo / "shared" / "ids.py").write_text("def new_id():\n    return 'x'\n", encoding="utf-8")
    (repo / "billing" / "engine.py").write_text("class Engine:\n    pass\n", encoding="utf-8")

    process = init(repo, repo / "arch" / "model.c4", "--report", str(tmp_path / "candidate.json"))

    assert process.returncode == 0, process.stderr
    candidate = json.loads((tmp_path / "candidate.json").read_text(encoding="utf-8"))
    assert candidate["islands"] == ["billing"]
    assert [(edge["source"], edge["target"]) for edge in candidate["edges"]] == [("orders", "shared")]
    assert all("billing" not in (edge["source"], edge["target"]) for edge in candidate["edges"])
    code, report = check(repo, repo / "arch" / "model.c4")
    assert (code, report["has_drift"]) == (0, False)


def test_shared_foundation_is_flagged_as_candidate_for_confirmation(tmp_path):
    repo = copy_fixture(tmp_path, "mini-shop")
    init(repo, repo / "arch" / "model.c4", "--report", str(tmp_path / "candidate.json"))

    candidate = json.loads((tmp_path / "candidate.json").read_text(encoding="utf-8"))
    assert candidate["shared_foundations"] == ["shared"]
    shared = next(module for module in candidate["modules"] if module["name"] == "shared")
    assert shared["role_hint"] == "shared-foundation"
    assert any("shared-foundation" in note and "请确认" in note for note in candidate["needs_confirmation"])
    assert "candidate: shared-foundation" in (repo / "arch" / "model.c4").read_text(encoding="utf-8")


def test_non_business_directories_are_skipped(tmp_path):
    repo = tmp_path / "mixed"
    for d in ("orders", "tests", "docs", "scripts", ".venv"):
        (repo / d).mkdir(parents=True)
    (repo / "orders" / "api.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "tests" / "test_api.py").write_text("from orders.api import x\n", encoding="utf-8")
    (repo / "docs" / "guide.py").write_text("y = 2\n", encoding="utf-8")

    process = init(repo, tmp_path / "model.c4", "--report", str(tmp_path / "candidate.json"))

    assert process.returncode == 0
    candidate = json.loads((tmp_path / "candidate.json").read_text(encoding="utf-8"))
    assert [module["name"] for module in candidate["modules"]] == ["orders"]
    assert candidate["edges"] == []  # tests -> orders 不算业务依赖
    # 隐藏目录（.venv）在列文件时就被跳过，不会进入一级目录清单；只有显式的非业务目录才记入 skipped
    assert set(candidate["skipped_dirs"]) == {"docs", "tests"}


def test_out_outside_repo_uses_safe_link_and_stays_zero_drift(tmp_path):
    """--out 写到 repo 之外时 link 仍应指回源码，init 自检和后续 check 都必须零漂移。"""
    repo = copy_fixture(tmp_path, "mini-shop")
    out = tmp_path / "elsewhere" / "nested" / "model.c4"

    process = init(repo, out, "--report", str(tmp_path / "candidate.json"))

    assert process.returncode == 0, process.stderr
    assert "self_check=no drift" in process.stdout
    code, report = check(repo, out)
    assert code == 0
    assert report["has_drift"] is False
    assert report["summary"]["undeclared_dependency"] == 0
    assert report["summary"]["missing_in_code"] == 0
    assert report["modules"] == ["inventory", "notifications", "orders", "payments", "shared"]


def test_cross_drive_link_uses_file_uri_and_still_binds(tmp_path, monkeypatch):
    """跨盘算不出相对路径时不能写出裸盘符，否则 LikeC4 会报 URI_WITH_SCHEMA。"""
    repo = tmp_path / "repo"
    (repo / "orders").mkdir(parents=True)
    (repo / "orders" / "api.py").write_text("VALUE = 1\n", encoding="utf-8")
    (repo / "payments").mkdir()
    (repo / "payments" / "api.py").write_text("from orders.api import VALUE\n", encoding="utf-8")
    from archatlas.drift_checker.model import load_declared
    from archatlas.init_gen.generator import render_c4, scan

    draft = scan(repo)

    def boom(*_args, **_kwargs):
        raise ValueError("different drives")

    monkeypatch.setattr("archatlas.init_gen.generator.os.path.relpath", boom)
    out = tmp_path / "out" / "model.c4"
    text = render_c4(draft, "application", out)

    assert "link file:///" in text
    assert re.search(r"(?m)^\s*link\s+[A-Za-z]:", text) is None
    out.parent.mkdir(parents=True)
    out.write_text(text, encoding="utf-8")
    declared = load_declared(out, repo)
    assert set(declared.modules) == {"orders", "payments"}


def test_app_name_with_hyphen_is_normalized_to_a_valid_identifier(tmp_path):
    """仓库名习惯的连字符应自动变成下划线，而不是报「必须是合法标识符」。"""
    repo = copy_fixture(tmp_path, "mini-shop")
    out = repo / "arch" / "model.c4"

    process = init(repo, out, "--app-name", "acme-billing")

    assert process.returncode == 0, process.stderr
    assert "application acme_billing 'Application'" in out.read_text(encoding="utf-8")
    code, report = check(repo, out)
    assert (code, report["has_drift"]) == (0, False)


def test_init_and_check_share_the_same_non_business_directory_filter(tmp_path):
    """init 跳过的 test/tests/__tests__ 目录，check 也不能把它们当成模块来扫。"""
    repo = tmp_path / "frontend-src"
    for module, files in {
        "panels": {"dashboard.py": "VALUE = 1\n"},
        "test": {"test_dashboard.py": "from panels.dashboard import VALUE\n"},
        "tests": {"test_dashboard.py": "from panels.dashboard import VALUE\n"},
        "__tests__": {"test_dashboard.py": "from panels.dashboard import VALUE\n"},
    }.items():
        for name, text in files.items():
            path = repo / module / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    out = repo / "arch" / "model.c4"

    process = init(repo, out, "--report", str(tmp_path / "candidate.json"))

    assert process.returncode == 0, process.stderr
    assert "self_check=no drift" in process.stdout
    code, report = check(repo, out)
    assert (code, report["has_drift"]) == (0, False)
    assert report["modules"] == ["panels"]
    candidate = json.loads((tmp_path / "candidate.json").read_text(encoding="utf-8"))
    assert set(candidate["skipped_dirs"]) == {"__tests__", "test", "tests"}


# ---- 失败路径 ----


def test_missing_repo_exits_with_error(tmp_path):
    process = init(tmp_path / "nope", tmp_path / "model.c4")

    assert process.returncode == 1
    assert "--repo" in process.stderr


def test_invalid_app_name_exits_with_error(tmp_path):
    repo = copy_fixture(tmp_path, "mini-shop")

    process = init(repo, repo / "arch" / "model.c4", "--app-name", "my app")

    assert process.returncode == 1
    assert "--app-name" in process.stderr


def test_invalid_format_argument_exits_with_error(tmp_path):
    process = init(tmp_path, tmp_path / "model.c4", "--format", "yaml")

    assert process.returncode == 1
