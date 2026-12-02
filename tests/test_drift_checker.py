"""drift_checker 的自动化测试。

用例 1–4 对应任务单的四个验收点；其余用例补充 import 写法覆盖与失败路径。
每个用例都通过 CLI 子进程运行并直接断言退出码，避免只测到内部函数。
"""
from __future__ import annotations

import ast
import json
import logging
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"

# 夹具里允许存在的全部跨模块依赖；inventory -> payments 故意不在此列
EXPECTED_EDGES = {
    ("orders", "payments"),
    ("orders", "inventory"),
    ("orders", "notifications"),
    ("orders", "shared"),
    ("inventory", "notifications"),
    ("inventory", "shared"),
    ("payments", "shared"),
    ("notifications", "shared"),
}


def run_checker(repo: Path, model: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "spikes.drift_checker", "--repo", str(repo), "--model", str(model), *extra],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def run_json(repo: Path, model: Path) -> tuple[int, dict]:
    process = run_checker(repo, model, "--format", "json")
    assert process.stderr == "", process.stderr
    return process.returncode, json.loads(process.stdout)


def model_of(repo: Path) -> Path:
    return repo / "arch" / "model.c4"


def copy_fixture(tmp_path: Path) -> Path:
    """把夹具复制到临时目录并返回副本根目录；之后的「改代码不改图」都在副本上进行。"""
    repo = tmp_path / "mini-shop"
    shutil.copytree(FIXTURE, repo, ignore=shutil.ignore_patterns("__pycache__"))
    return repo


def import_statements(path: Path) -> set[tuple[int, str]]:
    """文件里每条 import 语句的 (行号, 还原文本)，用来独立核对证据指向的确实是 import。"""
    tree = ast.parse(path.read_bytes())
    imports = (ast.Import, ast.ImportFrom)
    return {(node.lineno, ast.unparse(node)) for node in ast.walk(tree) if isinstance(node, imports)}


def insert_lines_after_last_import(path: Path, lines: list[str]) -> int:
    """把若干行插到 path 最后一条模块级 import 之后，返回插入块首行的行号（1-based）。"""
    tree = ast.parse(path.read_bytes())
    last_import_end = max(node.end_lineno for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom)))
    content = path.read_text(encoding="utf-8").splitlines(keepends=True)
    content[last_import_end:last_import_end] = [line + "\n" for line in lines]
    path.write_text("".join(content), encoding="utf-8")
    return last_import_end + 1


def remove_function(path: Path, name: str) -> None:
    """整块删除名为 name 的函数，连同它体内的 import 与调用。"""
    tree = ast.parse(path.read_bytes())
    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    assert len(functions) == 1, f"expected exactly one function named {name!r}"
    function = functions[0]
    first_line = min([function.lineno, *(decorator.lineno for decorator in function.decorator_list)])
    content = path.read_text(encoding="utf-8").splitlines(keepends=True)
    del content[first_line - 1 : function.end_lineno]
    path.write_text("".join(content), encoding="utf-8")


# ---- 用例 1：基线一致 ----


def test_baseline_has_no_drift_and_every_matched_edge_has_valid_evidence():
    code, report = run_json(FIXTURE, model_of(FIXTURE))

    assert code == 0
    assert report["has_drift"] is False
    assert report["undeclared_dependency"] == []
    assert report["missing_in_code"] == []
    assert report["modules"] == ["inventory", "notifications", "orders", "payments", "shared"]
    assert {(edge["source"], edge["target"]) for edge in report["matched"]} == EXPECTED_EDGES
    assert report["summary"] == {
        "declared": 8,
        "observed": 8,
        "matched": 8,
        "undeclared_dependency": 0,
        "missing_in_code": 0,
    }

    for edge in report["matched"]:
        assert edge["declared"], "matched 边必须带模型声明"
        assert edge["observed"], "matched 边必须带代码证据"
        for declaration in edge["declared"]:
            assert declaration["line"] >= 1
        for evidence in edge["observed"]:
            # 证据必须落在来源模块的文件里，指向一条真实存在的 import，且 import 的是目标模块
            assert evidence["file"].split("/")[0] == edge["source"]
            assert evidence["imported"].split(".")[0] == edge["target"]
            assert (evidence["line"], evidence["statement"]) in import_statements(FIXTURE / evidence["file"])


def test_markdown_is_the_default_output():
    process = run_checker(FIXTURE, model_of(FIXTURE))

    assert process.returncode == 0
    assert "- result: no drift" in process.stdout
    assert "## matched (8)" in process.stdout
    assert "## undeclared_dependency (0)" in process.stdout
    assert "## missing_in_code (0)" in process.stdout
    assert "`orders/service.py:4` `from payments.gateway import PaymentGateway`" in process.stdout


def test_relations_outside_module_scope_are_listed_instead_of_silently_dropped():
    _, report = run_json(FIXTURE, model_of(FIXTURE))

    skipped = {(item["source"], item["target"], item["reason"]) for item in report["not_reconciled"]}
    # 外部参与者：端点不属于任何模块
    assert ("shopper", "minishop.orders.api", "endpoint not bound to a module") in skipped
    # 模块内部关系：模块粒度下无法核验
    assert ("minishop.orders.api", "minishop.orders.place_order", "intra-module") in skipped
    assert all(edge["source"] != edge["target"] for edge in report["matched"])


# ---- 用例 2：故意只改代码不改图 ----


def test_new_inventory_to_payments_dependency_is_reported_as_undeclared(tmp_path):
    repo = copy_fixture(tmp_path)
    target = repo / "inventory" / "stock.py"
    first_line = insert_lines_after_last_import(
        target,
        [
            "",
            "",
            "def sync_payment_status(order_id: str) -> None:",
            '    """故意越界：库存域直接调用支付域。"""',
            "    from payments.gateway import PaymentGateway",
            "    PaymentGateway().refund(order_id)",
        ],
    )

    code, report = run_json(repo, model_of(repo))

    assert code == 2
    assert report["has_drift"] is True
    assert [(edge["source"], edge["target"]) for edge in report["undeclared_dependency"]] == [("inventory", "payments")]
    (evidence,) = report["undeclared_dependency"][0]["observed"]
    assert evidence["file"] == "inventory/stock.py"
    assert evidence["line"] == first_line + 4  # 插入块的第 5 行，正是新增的 import
    assert evidence["statement"] == "from payments.gateway import PaymentGateway"
    # 行号直接对着源码核对：该行就是新增的越界 import
    line = target.read_text(encoding="utf-8").splitlines()[evidence["line"] - 1]
    assert line.strip() == "from payments.gateway import PaymentGateway"
    # 精确性：只多出这一条漂移，原有 8 条边仍然 matched，没有误报 missing_in_code
    assert {(edge["source"], edge["target"]) for edge in report["matched"]} == EXPECTED_EDGES
    assert report["missing_in_code"] == []


@pytest.mark.parametrize(
    "statement",
    [
        "import payments.gateway",  # 直接 import 模块
        "from payments import gateway",  # 从包导入子模块
        "from payments.gateway import PaymentGateway",  # 从模块导入符号
    ],
)
def test_every_absolute_import_form_is_observed(tmp_path, statement):
    repo = copy_fixture(tmp_path)
    line = insert_lines_after_last_import(repo / "inventory" / "stock.py", [statement])

    code, report = run_json(repo, model_of(repo))

    assert code == 2
    (edge,) = report["undeclared_dependency"]
    assert (edge["source"], edge["target"]) == ("inventory", "payments")
    assert [(item["file"], item["line"], item["statement"]) for item in edge["observed"]] == [
        ("inventory/stock.py", line, statement)
    ]


# ---- 用例 3：故意删代码不改图 ----


def test_removed_orders_to_notifications_dependency_is_reported_as_missing(tmp_path):
    repo = copy_fixture(tmp_path)
    # 整块删掉通知逻辑：函数体内的延迟 import 和调用一起消失，模型保持不变
    remove_function(repo / "orders" / "service.py", "_notify")

    code, report = run_json(repo, model_of(repo))

    assert code == 2
    assert [(edge["source"], edge["target"]) for edge in report["missing_in_code"]] == [("orders", "notifications")]
    (declaration,) = report["missing_in_code"][0]["declared"]
    assert declaration["source"] == "minishop.orders.place_order"
    assert declaration["target"] == "minishop.notifications.dispatcher"
    assert report["missing_in_code"][0]["observed"] == []
    # 精确性：只少这一条边，没有牵连出 undeclared_dependency
    assert report["undeclared_dependency"] == []
    still_matched = {(edge["source"], edge["target"]) for edge in report["matched"]}
    assert still_matched == EXPECTED_EDGES - {("orders", "notifications")}


# ---- 用例 4：模块内调用不误报 ----


@pytest.mark.parametrize(
    "statement",
    [
        "from inventory.reservation import StockReservation",  # 绝对路径
        "from .reservation import StockReservation",  # 相对模块
        "from . import reservation",  # 相对包
    ],
)
def test_intra_module_imports_are_not_drift(tmp_path, statement):
    repo = copy_fixture(tmp_path)
    insert_lines_after_last_import(repo / "inventory" / "stock.py", [statement])

    code, report = run_json(repo, model_of(repo))

    assert code == 0
    assert report["undeclared_dependency"] == []
    assert report["missing_in_code"] == []
    assert {(edge["source"], edge["target"]) for edge in report["matched"]} == EXPECTED_EDGES


# ---- 夹具自身：是能真实运行的代码，而不只是能被 AST 解析的文本 ----


def test_fixture_runs_end_to_end(monkeypatch, caplog):
    """跨模块调用真实发生：下单会预占库存、扣款、发通知；库存不足时拒绝下单；取消会释放库存。"""
    monkeypatch.setattr(sys, "dont_write_bytecode", True)  # 不在夹具目录里留下 __pycache__
    monkeypatch.syspath_prepend(str(FIXTURE))
    from inventory.reservation import OutOfStock, StockReservation
    from inventory.stock import StockBook
    from orders.api import OrderApi
    from orders.repository import OrderRepository
    from orders.service import PlaceOrderService
    from payments.gateway import PaymentGateway
    from payments.reconciliation import Reconciler
    from shared.models import Money

    book = StockBook()
    book.restock("sku-1", 4)
    payments = PaymentGateway()
    api = OrderApi(PlaceOrderService(OrderRepository(), StockReservation(book), payments))

    with caplog.at_level(logging.INFO):
        order_id = api.place_order("customer-1", "sku-1", 2, 1999)
        assert Reconciler(payments).find_mismatches({order_id: Money(3998)}) == {}
        assert book.get_or_create("sku-1").available == 2
        with pytest.raises(OutOfStock):
            api.place_order("customer-1", "sku-1", 100, 100)
        api.cancel_order(order_id)

    assert book.get_or_create("sku-1").available == 4
    assert payments.charges() == {}
    # 通知域确实收到并路由了事件：库存域的低库存告警走短信，订单域的下单与取消走邮件
    assert [(record.name, record.getMessage()) for record in caplog.records] == [
        ("minishop.sms", "[sms] to=ops@example.com subject=Low stock body=sku-1: only 2 left"),
        ("minishop.email", f"[email] to=customer-1 subject=Order placed body=order {order_id}, total 39.98 USD"),
        ("minishop.email", f"[email] to=customer-1 subject=Order cancelled body=order {order_id}"),
    ]


# ---- 失败路径：对账没跑完时用 1，不能和漂移的 2 混淆 ----


def test_unparsable_model_exits_with_error_not_drift(tmp_path):
    repo = copy_fixture(tmp_path)
    model_of(repo).write_text("model {\n  orders.service ->\n}\n", encoding="utf-8")

    process = run_checker(repo, model_of(repo))

    assert process.returncode == 1
    assert process.stdout == ""
    assert "error:" in process.stderr


def test_unresolvable_reference_fails_loudly_instead_of_guessing(tmp_path):
    """LikeC4 允许按唯一后代名跳级引用；对账器解析不了就报错，因为猜错模块会给出错误的漂移结论。"""
    repo = copy_fixture(tmp_path)
    model = model_of(repo)
    model.write_text(
        model.read_text(encoding="utf-8").replace(
            "notifications.dispatcher.email ->", "notifications.email ->"
        ),
        encoding="utf-8",
    )

    process = run_checker(repo, model)

    assert process.returncode == 1
    assert "notifications.email" in process.stderr


def test_invalid_cli_arguments_exit_with_error(tmp_path):
    process = run_checker(FIXTURE, model_of(FIXTURE), "--format", "yaml")

    assert process.returncode == 1
