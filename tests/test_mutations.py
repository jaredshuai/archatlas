"""受控连续变更（mutation）测试：在临时 git 仓库里依次制造真实的演进场景。

每个场景都同时跑全量与增量对账，断言两者结论一致、没有假绿。
Python 夹具 examples/mini-shop 与 TS 夹具 examples/mini-web 各跑一遍。
"""
from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = REPO_ROOT / "examples"

Edge = tuple[str, str]
Drift = tuple[str, Edge]  # (分类, 边)：分类为 undeclared_dependency 或 missing_in_code


@dataclass(frozen=True)
class Scenario:
    """某种夹具上，各受控变更落在哪里、期望产生什么。"""

    name: str  # examples/ 下的目录名
    suffix: str
    violation_file: str  # 越界 import 插到这个文件里
    violation: tuple[str, ...]  # 插入的代码行
    violation_index: int  # 插入块里第几行（0-based）是越界 import
    violation_edge: Edge
    removal_file: str
    removal_specifier: str | None  # TS：删除含此说明符的行
    removal_function: str | None  # Python：整块删除这个函数
    removal_edge: Edge
    fake_import_file: str
    fake_imports: tuple[str, ...]  # 写在注释、字符串里的假 import
    rename: tuple[str, str]  # 同模块内 git mv：旧路径 → 新路径
    rename_replacements: tuple[tuple[str, str], ...]  # 所有源码文件里要跟着改的说明符
    rename_checked: tuple[str, ...]  # 重命名后增量模式应核验的模块
    move: tuple[str, str] | None  # 跨模块 git mv；None 表示该夹具不适用此场景
    move_drift: tuple[Drift, ...]  # 期望的漂移
    model_relation: str  # 同步改图时新增的 declared 关系
    model_anchor: str  # 新关系插在这一行之前
    quiet_file: str  # 只改动它时，只有它所在模块被核验
    quiet_module: str
    edge_touch_file: str  # 只改动它时，只有它所在模块的出边参与对账
    edge_touch_module: str
    loose_import: str  # 放进已有模块里一个未跟踪新文件的越界 import
    new_dir_import: str  # 放进全新一级目录的 import


PYTHON = Scenario(
    name="mini-shop",
    suffix=".py",
    violation_file="inventory/stock.py",
    violation=(
        "def sync_payment_status(order_id: str) -> None:",
        '    """故意越界：库存域直接调用支付域。"""',
        "    from payments.gateway import PaymentGateway",
        "    PaymentGateway().refund(order_id)",
    ),
    violation_index=2,
    violation_edge=("inventory", "payments"),
    removal_file="orders/service.py",
    removal_specifier=None,
    removal_function="_notify",
    removal_edge=("orders", "notifications"),
    fake_import_file="inventory/stock.py",
    fake_imports=(
        "# from payments.gateway import PaymentGateway",
        'PAYMENT_HELP = "from payments.gateway import PaymentGateway"',
    ),
    rename=("orders/repository.py", "orders/order_store.py"),
    rename_replacements=(("from .repository import OrderRepository", "from .order_store import OrderRepository"),),
    rename_checked=("orders",),
    move=("inventory/reservation.py", "shared/reservation.py"),
    move_drift=(
        ("missing_in_code", ("inventory", "notifications")),
        ("undeclared_dependency", ("shared", "notifications")),
    ),
    model_relation="    inventory.reservation -> payments.payment_gateway 'refunds through the gateway'",
    model_anchor="    orders.place_order -> payments.payment_gateway 'charges' {",
    quiet_file="shared/ids.py",
    quiet_module="shared",
    edge_touch_file="orders/repository.py",
    edge_touch_module="orders",
    loose_import="from payments.gateway import PaymentGateway\n",
    new_dir_import="from shared.ids import new_id\n",
)

TYPESCRIPT = Scenario(
    name="mini-web",
    suffix=".ts",
    violation_file="catalog/search.ts",
    violation=('import { CartService } from "../checkout/cart";',),
    violation_index=0,
    violation_edge=("catalog", "checkout"),
    removal_file="checkout/order.ts",
    removal_specifier='"../account/addresses"',
    removal_function=None,
    removal_edge=("checkout", "account"),
    fake_import_file="catalog/pricing.ts",
    fake_imports=(
        '// import { CartService } from "../checkout/cart";',
        '/* const lazy = () => import("../checkout/cart"); */',
        'const helpText = \'run import("../checkout/cart") to load the cart\';',
        'const helpJson = "export { CartService } from \\"../checkout/cart\\"";',
        'const helpTemplate = `require("../checkout/cart")`;',
        'const helpPattern = /import\\("(.*)"\\)/;',
    ),
    rename=("shared/logger.ts", "shared/log.ts"),
    rename_replacements=(('"../shared/logger"', '"../shared/log"'), ('"./logger"', '"./log"')),
    rename_checked=("account", "checkout", "shared"),
    move=("checkout/order.ts", "catalog/order.ts"),
    move_drift=(
        ("missing_in_code", ("checkout", "account")),
        ("undeclared_dependency", ("catalog", "account")),
    ),
    model_relation="    catalog.search -> checkout.cart 'peeks at the cart'",
    model_anchor="    checkout.cart -> catalog.pricing 'prices line items' {",
    quiet_file="shared/money.ts",
    quiet_module="shared",
    edge_touch_file="checkout/payment.ts",
    edge_touch_module="checkout",
    loose_import='import { CartService } from "../checkout/cart";\n',
    new_dir_import='import { money } from "../shared/money";\n',
)

BOTH = [pytest.param(PYTHON, id="python"), pytest.param(TYPESCRIPT, id="typescript")]

JAVA = Scenario(
    name="mini-billing",
    suffix=".java",
    violation_file="ledger/Ledger.java",
    violation=("import invoice.Invoice;",),
    violation_index=0,
    violation_edge=("ledger", "invoice"),  # 记账域禁止依赖发票域
    removal_file="ledger/Balance.java",
    removal_specifier="import shared.Money;",
    removal_function=None,
    removal_edge=("ledger", "shared"),  # 这条边只由 Balance.java 独占支撑
    fake_import_file="billing/BillingService.java",
    fake_imports=(
        "// import invoice.InvoiceRepository;",
        "/* import ledger.Ledger; */",
        'String help = "import invoice.Invoice;";',
        'String sample = """\nimport invoice.InvoicePolicy;\n""";',
    ),
    rename=("ledger/Balance.java", "ledger/AccountBalance.java"),
    rename_replacements=(("ledger.Balance", "ledger.AccountBalance"),),
    rename_checked=("billing", "ledger"),  # billing 引用了 Balance，两边的文件都变了
    move=None,
    move_drift=(),
    model_relation="    ledger.ledger_book -> invoice.invoice 'peeks at invoices'",
    model_anchor="    billing.billing_service -> ledger.journal_entry 'creates receivables' {",
    quiet_file="shared/Sequence.java",
    quiet_module="shared",
    edge_touch_file="invoice/InvoicePolicy.java",
    edge_touch_module="invoice",
    loose_import="import invoice.Invoice;\n",
    new_dir_import="import shared.Money;\n",
)

ALL_SCENARIOS = [*BOTH, pytest.param(JAVA, id="java")]


class Sandbox:
    """一个以夹具内容为基线的临时 git 仓库。"""

    def __init__(
        self,
        root: Path,
        scenario: Scenario | None = None,
        with_git: bool = True,
        files: dict[str, str] | None = None,
    ) -> None:
        self.root = root
        self.scenario = scenario
        if scenario is not None:
            shutil.copytree(EXAMPLES / scenario.name, root, ignore=shutil.ignore_patterns("__pycache__"))
        if files is not None:
            for relative, text in files.items():
                self.write(relative, text)
        if with_git:
            self.git("init", "-q")
            self.git("config", "core.autocrlf", "false")
            self.git("add", "-A")
            self.commit("baseline")

    def git(self, *args: str) -> str:
        process = subprocess.run(
            ["git", "-C", str(self.root), *args], capture_output=True, text=True, encoding="utf-8", check=False
        )
        assert process.returncode == 0, process.stderr
        return process.stdout

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git(
            "-c",
            "user.name=drift-checker",
            "-c",
            "user.email=drift-checker@example.com",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "-m",
            message,
        )

    # ---- 文件 ----

    def path(self, relative: str) -> Path:
        return self.root / relative

    def read(self, relative: str) -> str:
        return self.path(relative).read_text(encoding="utf-8")

    def write(self, relative: str, text: str) -> None:
        """写回文件，并保留它原有的换行风格，避免无关的整文件变更。"""
        path = self.path(relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        newline = "\r\n" if path.exists() and b"\r\n" in path.read_bytes() else "\n"
        path.write_text(text, encoding="utf-8", newline=newline)

    def source_files(self) -> list[Path]:
        return sorted(path for path in self.root.rglob(f"*{self.scenario.suffix}") if ".git" not in path.parts)

    # ---- 对账 ----

    def full(self) -> tuple[int, dict]:
        return self.run()

    def since(self, ref: str = "HEAD") -> tuple[int, dict]:
        return self.run("--changed-since", ref)

    def files(self, *paths: str) -> tuple[int, dict]:
        """--changed-files 的路径按进程 cwd 解析，所以这里传绝对路径。"""
        return self.run("--changed-files", *(str(self.path(path)) for path in paths))

    def run(self, *extra: str) -> tuple[int, dict]:
        """跑一次对账 CLI。退出码为 1（没跑成）时第二个元素是 {"stderr": ...}。"""
        process = subprocess.run(
            [
                sys.executable,
                "-m",
                "spikes.drift_checker",
                "--repo",
                str(self.root),
                "--model",
                str(self.root / "arch" / "model.c4"),
                "--format",
                "json",
                *extra,
            ],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if process.returncode == 1:
            return 1, {"stderr": process.stderr}
        return process.returncode, json.loads(process.stdout)


def drift_items(report: dict) -> list[Drift]:
    found = [("undeclared_dependency", edge_of(item)) for item in report["undeclared_dependency"]]
    return found + [("missing_in_code", edge_of(item)) for item in report["missing_in_code"]]


def edge_of(item: dict) -> Edge:
    return item["source"], item["target"]


def only_drift(report: dict) -> Drift:
    """报告里恰好一条漂移时返回它。"""
    found = drift_items(report)
    assert len(found) == 1, found
    return found[0]


def assert_no_drift(report: dict) -> None:
    assert report["undeclared_dependency"] == []
    assert report["missing_in_code"] == []


def matched_edges(report: dict) -> set[Edge]:
    return {edge_of(edge) for edge in report["matched"]}


# ---- 受控变更 ----


def insert_violation(box: Sandbox) -> tuple[str, int]:
    """新增一条越界的跨模块 import，不动模型。返回 (文件, import 所在行号)。"""
    scenario = box.scenario
    lines = box.read(scenario.violation_file).splitlines(keepends=True)
    if scenario.suffix == ".py":
        tree = ast.parse("".join(lines).encode())
        last_import = max(node.end_lineno for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom)))
        block = ["\n", "\n", *(line + "\n" for line in scenario.violation)]
        lines[last_import:last_import] = block
        line_number = last_import + 3 + scenario.violation_index
    else:
        first_import = next(index for index, line in enumerate(lines) if re.match(r"(import|export)\b", line))
        lines[first_import:first_import] = [line + "\n" for line in scenario.violation]
        line_number = first_import + 1 + scenario.violation_index
    box.write(scenario.violation_file, "".join(lines))
    return scenario.violation_file, line_number


def remove_edge_evidence(box: Sandbox) -> None:
    """删掉某条跨模块依赖的全部代码证据，不动模型。"""
    scenario = box.scenario
    lines = box.read(scenario.removal_file).splitlines(keepends=True)
    if scenario.removal_function is not None:
        tree = ast.parse("".join(lines).encode())
        functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)]
        function = next(node for node in functions if node.name == scenario.removal_function)
        del lines[function.lineno - 1 : function.end_lineno]
    else:
        kept = [line for line in lines if scenario.removal_specifier not in line]
        assert len(kept) < len(lines), "没有找到要删除的 import"
        lines = kept
    box.write(scenario.removal_file, "".join(lines))


def add_fake_imports(box: Sandbox) -> None:
    """在注释、字符串、模板与正则里写上 import 样式的文字。"""
    box.write(
        box.scenario.fake_import_file,
        box.read(box.scenario.fake_import_file).rstrip("\n") + "\n\n" + "\n".join(box.scenario.fake_imports) + "\n",
    )


def rename_within_module(box: Sandbox) -> None:
    """git mv 一个文件，并把各处说明符改成新名字。只重写内容确实变了的文件。"""
    old, new = box.scenario.rename
    box.git("mv", old, new)
    for path in box.source_files():
        before = path.read_text(encoding="utf-8")
        after = before
        for source, target in box.scenario.rename_replacements:
            after = after.replace(source, target)
        if after != before:
            box.write(path.relative_to(box.root).as_posix(), after)


def declare_violation(box: Sandbox) -> None:
    """把越界的那条依赖同步写进模型。"""
    model = "arch/model.c4"
    lines = box.read(model).splitlines(keepends=True)
    index = next(i for i, line in enumerate(lines) if line.rstrip("\n") == box.scenario.model_anchor)
    lines.insert(index, box.scenario.model_relation + "\n")
    box.write(model, "".join(lines))


def append_comment(box: Sandbox, relative: str) -> None:
    marker = "#" if box.scenario.suffix == ".py" else "//"
    box.write(relative, box.read(relative).rstrip("\n") + f"\n\n{marker} 没有行为变化的注释\n")


# ---- 1. 新增越界 import ----


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_new_violating_import_is_caught_by_full_and_incremental(tmp_path, scenario):
    box = Sandbox(tmp_path / "repo", scenario)
    file, line = insert_violation(box)

    full_code, full = box.full()
    incremental_code, incremental = box.since()

    assert (full_code, incremental_code) == (2, 2)
    for report in (full, incremental):
        assert only_drift(report) == ("undeclared_dependency", scenario.violation_edge)
        (evidence,) = report["undeclared_dependency"][0]["observed"]
        assert (evidence["file"], evidence["line"]) == (file, line)
        # 行号直接对着源码核对：这一行确实写着那条 import
        assert evidence["statement"] in box.read(file).splitlines()[line - 1]
    assert incremental["scope"] == "incremental"
    assert incremental["checked_modules"] == [scenario.violation_edge[0]]
    assert scenario.violation_edge[0] in full["checked_modules"]
    # 直接传变更文件，结论与 --changed-since 相同
    code, by_files = box.files(file)
    assert code == 2
    assert by_files["undeclared_dependency"] == full["undeclared_dependency"]


# ---- 2. 删除跨模块 import ----


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_removed_import_is_caught_by_full_and_incremental(tmp_path, scenario):
    box = Sandbox(tmp_path / "repo", scenario)
    remove_edge_evidence(box)

    full_code, full = box.full()
    incremental_code, incremental = box.since()

    assert (full_code, incremental_code) == (2, 2)
    for report in (full, incremental):
        assert only_drift(report) == ("missing_in_code", scenario.removal_edge)
        # 指出模型里过时的声明，并且不再有代码证据
        assert report["missing_in_code"][0]["declared"]
        assert report["missing_in_code"][0]["observed"] == []


# ---- 3. 同模块内重命名 ----


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_rename_within_a_module_does_not_report_drift(tmp_path, scenario):
    box = Sandbox(tmp_path / "repo", scenario)
    rename_within_module(box)

    full_code, full = box.full()
    incremental_code, incremental = box.since()

    assert (full_code, incremental_code) == (0, 0)
    for report in (full, incremental):
        assert_no_drift(report)
    # 重命名的两头都在变更集里：旧路径已不存在，新路径是新增
    old, new = scenario.rename
    assert {old, new} <= set(incremental["changed_files"])
    # 所在目录仍有其他源码，模块清单没有翻转，所以不必退回全量
    assert incremental["scope"] == "incremental"
    assert incremental["checked_modules"] == sorted(scenario.rename_checked)
    assert box.files(old, new)[0] == 0


# ---- 4. 注释或字符串里的假 import ----


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_fake_imports_in_comments_and_strings_are_not_drift(tmp_path, scenario):
    box = Sandbox(tmp_path / "repo", scenario)
    add_fake_imports(box)

    for code, report in (box.full(), box.since()):
        assert code == 0
        assert_no_drift(report)


# ---- 5. 代码与模型同步更新 ----


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_syncing_the_model_falls_back_to_full_and_reports_no_drift(tmp_path, scenario):
    box = Sandbox(tmp_path / "repo", scenario)
    insert_violation(box)
    declare_violation(box)

    full_code, full = box.full()
    incremental_code, incremental = box.since()

    assert (full_code, incremental_code) == (0, 0)
    assert incremental["scope"] == "full"
    assert incremental["fallback_reason"] == "model changed"
    assert incremental["skipped_modules"] == []
    assert incremental["checked_modules"] == full["checked_modules"]
    assert_no_drift(incremental)
    # 同步之后，这条依赖在两个证据层都有记录
    edge = next(edge for edge in incremental["matched"] if edge_of(edge) == scenario.violation_edge)
    assert edge["declared"] and edge["observed"]


# ---- 6. 未改动模块不被误报 ----


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_untouched_module_with_declared_edges_is_not_reported_as_missing(tmp_path, scenario):
    box = Sandbox(tmp_path / "repo", scenario)
    append_comment(box, scenario.edge_touch_file)

    code, report = box.since()

    assert code == 0
    assert report["scope"] == "incremental"
    assert report["checked_modules"] == [scenario.edge_touch_module]
    assert_no_drift(report)
    # 只有被核验模块的出边出现在 matched 里；其余模块的声明边既不算 matched，也不算 missing
    assert all(edge[0] == scenario.edge_touch_module for edge in matched_edges(report))
    assert matched_edges(report) == {
        edge for edge in matched_edges(box.full()[1]) if edge[0] == scenario.edge_touch_module
    }
    assert scenario.edge_touch_module not in report["skipped_modules"]


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_incremental_no_drift_only_covers_checked_modules(tmp_path, scenario):
    """别的模块里早就存在的漂移不会被增量模式报出来——报告必须如实说明它没核验哪些模块。"""
    box = Sandbox(tmp_path / "repo", scenario)
    insert_violation(box)
    box.commit("pre-existing drift")
    append_comment(box, scenario.quiet_file)

    code, report = box.since()

    assert code == 0
    assert report["scope"] == "incremental"
    assert report["checked_modules"] == [scenario.quiet_module]
    assert scenario.violation_edge[0] in report["skipped_modules"]
    assert_no_drift(report)
    assert matched_edges(report) == set()
    # 全量仍然看得到那条既有漂移
    assert only_drift(box.full()[1]) == ("undeclared_dependency", scenario.violation_edge)


# ---- 7. 跨模块移动、未跟踪新文件、全新目录 ----


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_moving_a_file_across_modules_is_caught_by_full_and_incremental(tmp_path, scenario):
    if scenario.move is None:
        pytest.skip("该夹具每条跨模块边都有多条证据，移动单个文件不会让任何边消失，场景不适用")
    box = Sandbox(tmp_path / "repo", scenario)
    box.git("mv", *scenario.move)

    full_code, full = box.full()
    incremental_code, incremental = box.since()

    assert (full_code, incremental_code) == (2, 2)
    for report in (full, incremental):
        assert sorted(drift_items(report)) == sorted(scenario.move_drift)
    assert incremental["scope"] == "incremental"
    assert {scenario.move[0].split("/")[0], scenario.move[1].split("/")[0]} <= set(incremental["checked_modules"])


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_untracked_file_with_a_violation_is_not_a_false_green(tmp_path, scenario):
    """git diff 看不到从未 add 过的文件；漏掉它，一个新文件里的越界 import 就会被静默放过。"""
    box = Sandbox(tmp_path / "repo", scenario)
    created = f"{scenario.violation_edge[0]}/brand-new{scenario.suffix}"
    box.write(created, scenario.loose_import)

    code, report = box.since()

    assert code == 2
    assert only_drift(report) == ("undeclared_dependency", scenario.violation_edge)
    (evidence,) = report["undeclared_dependency"][0]["observed"]
    assert (evidence["file"], evidence["line"]) == (created, 1)


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_new_top_level_directory_falls_back_to_full(tmp_path, scenario):
    """全新的一级目录会改变其他模块 import 的解析结果，这时增量结论不可信，必须退回全量。"""
    box = Sandbox(tmp_path / "repo", scenario)
    box.write(f"legacy/notes{scenario.suffix}", scenario.new_dir_import)

    code, report = box.since()

    assert code == 2
    assert report["scope"] == "full"
    assert report["fallback_reason"] == "module inventory changed"
    assert only_drift(report) == ("undeclared_dependency", ("legacy", "shared"))


@pytest.mark.parametrize("scenario", ALL_SCENARIOS)
def test_deleting_a_whole_module_falls_back_to_full(tmp_path, scenario):
    """模块目录被整个删掉：声明边的目标模块不复存在，必须全部报成 missing_in_code。

    这是一条回归用例。此前模块绑定取决于目录是否存在，目录一删，指向它的声明边就被
    悄悄挪进 not_reconciled，对账反而报「无漂移」。
    """
    box = Sandbox(tmp_path / "repo", scenario)
    module = scenario.quiet_module  # 没有出边、但被其他模块依赖的模块
    declared_into_module = {edge for edge in matched_edges(box.full()[1]) if edge[1] == module}
    assert declared_into_module
    box.git("rm", "-r", "-q", module)

    code, report = box.since()

    assert code == 2
    assert report["scope"] == "full"
    assert report["fallback_reason"] == "module inventory changed"
    assert sorted(drift_items(report)) == sorted(("missing_in_code", edge) for edge in declared_into_module)


# ---- 参数与环境的失败路径：对账没跑成用 1 ----


@pytest.mark.parametrize(
    "extra",
    [
        ("--changed-since", "HEAD", "--changed-files", "x"),
        ("--changed-since", "no-such-ref"),
        ("--changed-since", "--output=elsewhere"),
    ],
    ids=["both-options", "unknown-ref", "ref-looking-like-an-option"],
)
def test_invalid_incremental_arguments_exit_with_error(tmp_path, extra):
    box = Sandbox(tmp_path / "repo", PYTHON)

    code, report = box.run(*extra)

    assert code == 1
    assert "error:" in report["stderr"]


def test_changed_files_outside_repo_exit_with_error(tmp_path):
    box = Sandbox(tmp_path / "repo", PYTHON)

    code, report = box.files(str(tmp_path / "elsewhere.py"))

    assert code == 1
    assert "--repo" in report["stderr"]


def test_changed_since_outside_a_git_repository_exits_with_error(tmp_path):
    box = Sandbox(tmp_path / "repo", PYTHON, with_git=False)

    code, report = box.since()

    assert code == 1
    assert "git" in report["stderr"]


# ---- Python 命名空间包（无顶层 __init__.py）增量回退 ----

NAMESPACE_MODEL = """\
specification {
  element module
}
model {
  module orders {
    link ../orders
  }
  module payments {
    link ../payments
  }
  orders -> payments 'pays'
}
"""


def test_deleting_file_from_python_namespace_package_falls_back_to_full(tmp_path):
    """命名空间包（无 __init__.py）删掉一个 .py 文件但目录内还有其他源码时，必须退回全量。"""
    box = Sandbox(
        tmp_path / "repo",
        files={
            "arch/model.c4": NAMESPACE_MODEL,
            "orders/service.py": "from payments.pay import charge\n",
            "payments/pay.py": "def charge() -> None:\n    pass\n",
            "payments/other.py": "def other() -> None:\n    pass\n",
        },
    )
    box.git("rm", "-q", "payments/pay.py")

    full_code, full = box.full()
    incremental_code, incremental = box.since()

    assert (full_code, incremental_code) == (2, 2)
    assert incremental["scope"] == "full"
    assert incremental["fallback_reason"] == "module inventory changed"
    assert only_drift(incremental) == ("missing_in_code", ("orders", "payments"))
    assert only_drift(full) == ("missing_in_code", ("orders", "payments"))
    assert incremental["missing_in_code"] == full["missing_in_code"]


def test_adding_file_to_python_namespace_package_falls_back_to_full(tmp_path):
    """命名空间包新增 .py 文件时，其他模块里原本未知的 import 会变成内部依赖，必须退回全量。"""
    model_without_edge = NAMESPACE_MODEL.replace("  orders -> payments 'pays'\n", "")
    box = Sandbox(
        tmp_path / "repo",
        files={
            "arch/model.c4": model_without_edge,
            "orders/service.py": "from payments.extra import run\n",
            "payments/other.py": "def other() -> None:\n    pass\n",
        },
    )
    box.write("payments/extra.py", "def run() -> None:\n    pass\n")

    code, report = box.since()

    assert code == 2
    assert report["scope"] == "full"
    assert report["fallback_reason"] == "module inventory changed"
    assert only_drift(report) == ("undeclared_dependency", ("orders", "payments"))


@pytest.mark.parametrize("action", ["delete", "add"])
def test_toggling_top_level_init_py_falls_back_to_full(tmp_path, action):
    """顶层 __init__.py 的新增或删除会改变命名空间包身份，必须退回全量。"""
    files = {
        "arch/model.c4": NAMESPACE_MODEL,
        "orders/service.py": "from payments.pay import charge\n",
        "payments/pay.py": "def charge() -> None:\n    pass\n",
    }
    if action == "delete":
        files["payments/__init__.py"] = ""
    box = Sandbox(tmp_path / "repo", files=files)
    if action == "delete":
        box.git("rm", "-q", "payments/__init__.py")
    else:
        box.write("payments/__init__.py", "")

    code, report = box.since()

    assert code == 0
    assert report["scope"] == "full"
    assert report["fallback_reason"] == "module inventory changed"
