"""身份连续性与迁移提案引擎（spikes/identity）的受控重构测试。

每个场景都在临时 git 仓库里真实构造两个提交，再用 CLI 子进程对比，直接断言退出码与 JSON：
1. 整模块 git mv 重命名 → rename
2. 单模块拆分为两个 → split，两个目标都有符号证据
3. 两个模块合并为一个 → merge
4. 只改函数体 → 零迁移提案
5. 全新无关模块新增 → new_candidate，不绑旧模块
另加：弱相似 → ambiguous；persisted 模块内文件移动 → move 且身份不变；所有提案恒为 requires_confirmation。
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]

# 一个最小的三模块 Python 项目：每个模块两三个顶层符号，彼此有 import
BASELINE: dict[str, str] = {
    "payments/gateway.py": (
        "from shared.ids import new_id\n"
        "from shared.models import Money\n\n\n"
        "class PaymentGateway:\n"
        "    def charge(self, amount: Money) -> str:\n"
        "        return new_id('ch')\n\n\n"
        "def refund(charge_id: str) -> None:\n"
        "    pass\n"
    ),
    "payments/reconciliation.py": (
        "from payments.gateway import PaymentGateway\n\n\n"
        "class Reconciler:\n"
        "    def __init__(self, gateway: PaymentGateway) -> None:\n"
        "        self.gateway = gateway\n\n\n"
        "def find_mismatches(reconciler: Reconciler) -> dict:\n"
        "    return {}\n"
    ),
    "inventory/stock.py": (
        "from shared.ids import new_id\n\n\n"
        "class StockBook:\n"
        "    def restock(self, sku: str, qty: int) -> None:\n"
        "        self._adjust(sku, qty)\n\n\n"
        "def available(book: StockBook, sku: str) -> int:\n"
        "    return 0\n"
    ),
    "inventory/reservation.py": (
        "from inventory.stock import StockBook\n\n\n"
        "class StockReservation:\n"
        "    def reserve(self, book: StockBook, sku: str, qty: int) -> str:\n"
        "        return 'r1'\n\n\n"
    ),
    "warehouse/bins.py": (
        "from shared.models import Money\n\n\n"
        "class BinMap:\n"
        "    def locate(self, sku: str) -> str:\n"
        "        return 'A1'\n\n\n"
    ),
    "shared/ids.py": "def new_id(prefix: str) -> str:\n    return prefix + '-1'\n\n\nclass IdGenerator:\n    pass\n",
    "shared/models.py": "class Money:\n    def __init__(self, amount: int) -> None:\n        self.amount = amount\n\n\nclass Sku:\n    pass\n",
}


def git(repo: Path, *args: str) -> str:
    process = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", check=False)
    assert process.returncode == 0, process.stderr
    return process.stdout


def commit_all(repo: Path, message: str) -> str | None:
    """提交全部变更；没有变更时返回 None 而不是报错。"""
    git(repo, "add", "-A")
    if not git(repo, "status", "--porcelain").strip():
        return None
    git(repo, "-c", "user.name=identity-test", "-c", "user.email=identity@example.com", "-c", "commit.gpgsign=false", "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "--short", "HEAD").strip()


def write_all(repo: Path, files: dict[str, str]) -> None:
    for relative, text in files.items():
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def make_repo(tmp_path: Path, mutate: Callable[[Path], None]) -> tuple[Path, str, str]:
    """建一个含基线提交的临时仓库，执行 mutate 后再提交一次；返回 (repo, base, head)。"""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "core.autocrlf", "false")
    write_all(repo, BASELINE)
    base = commit_all(repo, "baseline")
    assert base is not None
    mutate(repo)
    head = commit_all(repo, "refactor") or base  # 无变更时 head == base
    return repo, base, head


def run(repo: Path, base: str, head: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "spikes.identity", "--repo", str(repo), "--base", base, "--head", head, *extra],
        cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", check=False,
    )


def run_json(repo: Path, base: str, head: str) -> dict:
    process = run(repo, base, head, "--format", "json")
    assert process.returncode == 0, process.stderr
    assert process.stderr == ""
    return json.loads(process.stdout)


def by_kind(report: dict, kind: str) -> list[dict]:
    return [proposal for proposal in report["proposals"] if proposal["kind"] == kind]


def assert_all_require_confirmation(report: dict) -> None:
    assert report["summary"]["all_require_confirmation"] is True
    for proposal in report["proposals"]:
        assert proposal["status"] == "requires_confirmation"
        # 提案里没有「确认」相关字段：inferred 提案不可能携带 confirmed 语义
        assert "confirmed" not in {key for key in proposal if key != "status"}


# ---- 1. 整模块重命名 ----


def test_whole_module_rename_is_proposed_with_git_and_symbol_evidence(tmp_path):
    def mutate(repo: Path) -> None:
        git(repo, "mv", "payments", "billing")
        # 目录改名后模块内部的相互 import 要跟着改，否则代码跑不起来；这不影响符号集合
        for path in (repo / "billing").glob("*.py"):
            path.write_text(path.read_text(encoding="utf-8").replace("from payments.", "from billing."), encoding="utf-8")

    repo, base, head = make_repo(tmp_path, mutate)

    report = run_json(repo, base, head)

    assert report["summary"]["removed_modules"] == ["payments"]
    assert report["summary"]["added_modules"] == ["billing"]
    (proposal,) = by_kind(report, "rename")
    assert proposal["source_modules"] == ["payments"]
    assert proposal["target_modules"] == ["billing"]
    (similarity,) = proposal["similarities"]
    assert similarity["source"] == "payments" and similarity["target"] == "billing"
    assert similarity["score"] >= 0.6
    assert similarity["git_rename_ratio"] == 1.0  # 两个文件都被 git -M 判定为 R
    assert similarity["symbol_overlap"] == 1.0  # PaymentGateway / refund / Reconciler / find_mismatches 全部保留
    kinds = {item["kind"] for item in proposal["evidence"]}
    assert {"git_rename", "symbol"} <= kinds
    assert_all_require_confirmation(report)


# ---- 2. 单模块拆分 ----


def test_module_split_into_two_is_proposed_with_symbol_evidence_for_each_target(tmp_path):
    def mutate(repo: Path) -> None:
        git(repo, "rm", "-rq", "payments")
        write_all(
            repo,
            {
                "invoicing/reconciliation.py": (
                    "from shared.models import Money\n\n\n"
                    "class Reconciler:\n"
                    "    def __init__(self) -> None:\n"
                    "        pass\n\n\n"
                    "def find_mismatches(reconciler: Reconciler) -> dict:\n"
                    "    return {}\n"
                ),
                "charging/gateway.py": (
                    "from shared.ids import new_id\n"
                    "from shared.models import Money\n\n\n"
                    "class PaymentGateway:\n"
                    "    def charge(self, amount: Money) -> str:\n"
                    "        return new_id('ch')\n\n\n"
                    "def refund(charge_id: str) -> None:\n"
                    "    pass\n"
                ),
            },
        )

    repo, base, head = make_repo(tmp_path, mutate)

    report = run_json(repo, base, head)

    (proposal,) = by_kind(report, "split")
    assert proposal["source_modules"] == ["payments"]
    assert sorted(proposal["target_modules"]) == ["charging", "invoicing"]
    similarities = {(item["source"], item["target"]): item for item in proposal["similarities"]}
    # 两个目标各自持有 source 的一部分符号
    assert set(similarities[("payments", "charging")]["shared_symbols"]) == {"PaymentGateway", "refund"}
    assert set(similarities[("payments", "invoicing")]["shared_symbols"]) == {"Reconciler", "find_mismatches"}
    # 没有任何一个目标单独达到 STRONG：这正是「拆分」而不是「重命名」的判据
    assert all(item["score"] < 0.6 for item in similarities.values())
    assert "拆分" in proposal["reason"]
    # 拆分后不应再把 invoicing / charging 误判为 rename 或 new_candidate
    assert by_kind(report, "rename") == []
    assert by_kind(report, "new_candidate") == []
    assert_all_require_confirmation(report)


# ---- 3. 两个模块合并 ----


def test_two_modules_merging_into_one_is_proposed(tmp_path):
    def mutate(repo: Path) -> None:
        git(repo, "rm", "-rq", "inventory", "warehouse")
        write_all(
            repo,
            {
                "fulfillment/stock.py": (
                    "from shared.ids import new_id\n\n\n"
                    "class StockBook:\n"
                    "    def restock(self, sku: str, qty: int) -> None:\n"
                    "        pass\n\n\n"
                    "def available(book: StockBook, sku: str) -> int:\n"
                    "    return 0\n"
                ),
                "fulfillment/reservation.py": (
                    "from fulfillment.stock import StockBook\n\n\n"
                    "class StockReservation:\n"
                    "    def reserve(self, book: StockBook, sku: str, qty: int) -> str:\n"
                    "        return 'r1'\n"
                ),
                "fulfillment/bins.py": "class BinMap:\n    def locate(self, sku: str) -> str:\n        return 'A1'\n",
            },
        )

    repo, base, head = make_repo(tmp_path, mutate)

    report = run_json(repo, base, head)

    (proposal,) = by_kind(report, "merge")
    assert sorted(proposal["source_modules"]) == ["inventory", "warehouse"]
    assert proposal["target_modules"] == ["fulfillment"]
    similarities = {(item["source"], item["target"]): item for item in proposal["similarities"]}
    assert similarities[("inventory", "fulfillment")]["symbol_overlap"] >= 0.2
    assert similarities[("warehouse", "fulfillment")]["shared_symbols"] == ["BinMap"]
    assert "合并" in proposal["reason"]
    assert by_kind(report, "ambiguous") == []
    assert_all_require_confirmation(report)


# ---- 4. 正常小改动 ----


def test_function_body_change_produces_no_migration_proposal(tmp_path):
    def mutate(repo: Path) -> None:
        path = repo / "payments" / "gateway.py"
        path.write_text(
            path.read_text(encoding="utf-8").replace("return new_id('ch')", "return new_id('ch') + '-v2'"),
            encoding="utf-8",
        )

    repo, base, head = make_repo(tmp_path, mutate)

    report = run_json(repo, base, head)

    assert report["summary"]["removed_modules"] == []
    assert report["summary"]["added_modules"] == []
    assert report["summary"]["persisted_modules"] == ["inventory", "payments", "shared", "warehouse"]
    assert report["proposals"] == []


# ---- 5. 全新无关模块 ----


def test_unrelated_new_module_is_a_new_candidate_not_bound_to_any_old_one(tmp_path):
    def mutate(repo: Path) -> None:
        # 新增一个与任何旧模块都无符号重叠的模块；同时删掉一个模块制造「有旧模块消失」的局面
        git(repo, "rm", "-rq", "warehouse")
        write_all(repo, {"notifications/dispatcher.py": "class Dispatcher:\n    def send(self, message: str) -> None:\n        pass\n\n\ndef channel_for(message: str) -> str:\n    return 'email'\n"})

    repo, base, head = make_repo(tmp_path, mutate)

    report = run_json(repo, base, head)

    (new,) = by_kind(report, "new_candidate")
    assert new["source_modules"] == []
    assert new["target_modules"] == ["notifications"]
    assert "不绑定" in new["reason"]
    # 消失的 warehouse 与 notifications 没有重叠：不得被绑成 rename / split / merge
    assert by_kind(report, "rename") == []
    assert by_kind(report, "split") == []
    assert by_kind(report, "merge") == []
    # warehouse 消失且无相似模块：显式报 ambiguous，而不是静默忽略
    (ambiguous,) = by_kind(report, "ambiguous")
    assert ambiguous["source_modules"] == ["warehouse"]
    assert ambiguous["target_modules"] == []
    assert "不猜测" in ambiguous["reason"]
    assert_all_require_confirmation(report)


# ---- 补充：弱相似 → ambiguous；模块内文件移动 → move 且身份不变 ----


def test_weak_similarity_is_ambiguous_not_rename(tmp_path):
    def mutate(repo: Path) -> None:
        # payments 消失；reports 模块只共享两个符号（PaymentGateway / refund），其余全不同：符号重叠 ≥ WEAK 但综合分 < STRONG
        git(repo, "rm", "-rq", "payments")
        write_all(
            repo,
            {
                "reports/summary.py": (
                    "from shared.models import Money\n\n\n"
                    "def refund(charge_id: str) -> None:\n"
                    "    pass\n\n\n"
                    "class PaymentGateway:\n"
                    "    def charge(self, amount: Money) -> str:\n"
                    "        return 'ch'\n\n\n"
                    "class MonthlySummary:\n"
                    "    def render(self) -> str:\n"
                    "        return ''\n\n\n"
                    "class TrendChart:\n"
                    "    pass\n\n\n"
                    "def export_rows(summary: MonthlySummary) -> list:\n"
                    "    return []\n"
                ),
            },
        )

    repo, base, head = make_repo(tmp_path, mutate)

    report = run_json(repo, base, head)

    assert by_kind(report, "rename") == []
    (proposal,) = by_kind(report, "ambiguous")
    assert proposal["source_modules"] == ["payments"]
    assert proposal["target_modules"] == ["reports"]
    assert "未达" in proposal["reason"]
    assert proposal["similarities"][0]["score"] < 0.6
    assert set(proposal["similarities"][0]["shared_symbols"]) == {"PaymentGateway", "refund"}
    assert by_kind(report, "new_candidate") == []  # reports 已被标为弱匹配候选，不再重复报新模块
    assert_all_require_confirmation(report)


def test_file_moved_within_a_persisted_module_keeps_identity(tmp_path):
    def mutate(repo: Path) -> None:
        git(repo, "mv", "payments/reconciliation.py", "payments/recon.py")
        path = repo / "payments" / "gateway.py"
        # 没有其他文件 import reconciliation，所以不需要改引用；只补一行注释制造内容差异
        path.write_text(path.read_text(encoding="utf-8") + "\n# moved reconciliation -> recon\n", encoding="utf-8")

    repo, base, head = make_repo(tmp_path, mutate)

    report = run_json(repo, base, head)

    assert report["summary"]["removed_modules"] == []
    (proposal,) = by_kind(report, "move")
    assert proposal["source_modules"] == proposal["target_modules"] == ["payments"]
    assert "身份不变" in proposal["reason"]
    (evidence,) = [item for item in proposal["evidence"] if item["kind"] == "git_rename"]
    assert "payments/reconciliation.py → payments/recon.py" in evidence["detail"]
    assert by_kind(report, "rename") == []
    assert by_kind(report, "split") == []
    assert_all_require_confirmation(report)


# ---- 失败路径与输出格式 ----


def test_markdown_output_is_readable(tmp_path):
    def mutate(repo: Path) -> None:
        git(repo, "mv", "payments", "billing")

    repo, base, head = make_repo(tmp_path, mutate)

    process = run(repo, base, head)

    assert process.returncode == 0
    text = process.stdout
    assert text.startswith("# Identity migration proposals")
    assert "## 重命名 · requires_confirmation" in text
    assert "modules: `payments → billing`" in text
    assert "evidence [git_rename]" in text
    assert "require human confirmation" in text


def test_unknown_ref_exits_with_error(tmp_path):
    repo, base, _ = make_repo(tmp_path, lambda repo: None)

    process = run(repo, base, "no-such-ref")

    assert process.returncode == 1
    assert "error:" in process.stderr
    assert process.stdout == ""


def test_invalid_format_exits_with_error(tmp_path):
    repo, base, head = make_repo(tmp_path, lambda repo: None)

    process = run(repo, base, head, "--format", "yaml")

    assert process.returncode == 1
