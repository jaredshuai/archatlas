"""Java 依赖提取器（spikes/drift_checker/java_imports.py）的自动化测试。

用例 1 覆盖词法级提取（普通 / static / 通配 import，注释、字符串、文本块里的假 import 不误报）；
用例 2–5 对应任务单：夹具基线零漂移、注入 ledger -> invoice 违规（全量与增量）、删除依赖、
同模块内重命名不误报。全量 / 增量一致性与其余演进场景由 tests/test_mutations.py 的 java 参数统一覆盖。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from spikes.drift_checker.java_imports import (
    extract_java_imports,
    extract_java_package,
    infer_java_package_prefixes,
    resolve_java_import,
)
from spikes.drift_checker.observed import ImportEvidence, extract_observed

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-billing"


def copy_fixture(tmp_path: Path) -> Path:
    """把 Java 夹具复制到临时目录；之后的「改代码不改图」都在副本上进行。"""
    repo = tmp_path / "mini-billing"
    shutil.copytree(FIXTURE, repo, ignore=shutil.ignore_patterns("__pycache__"))
    return repo

# 夹具里允许存在的全部跨模块依赖；ledger -> invoice 与 invoice -> ledger 故意不在此列
EXPECTED_EDGES = {
    ("billing", "invoice"),
    ("billing", "ledger"),
    ("billing", "shared"),
    ("invoice", "shared"),
    ("ledger", "shared"),
}


def run_checker(repo: Path, model: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "spikes.drift_checker", "--repo", str(repo), "--model", str(model), "--format", "json", *extra],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def run_json(repo: Path, model: Path, *extra: str) -> tuple[int, dict]:
    process = run_checker(repo, model, *extra)
    if process.returncode == 1:
        return 1, {"stderr": process.stderr}
    return process.returncode, json.loads(process.stdout)


def model_of(repo: Path) -> Path:
    return repo / "arch" / "model.c4"


def scan(tmp_path: Path, files: dict[str, str]) -> dict[tuple[str, str], list[tuple[str, int, str]]]:
    """在临时目录里扫描一组 Java 文件，返回 {(来源模块, 目标模块): [(file, line, statement)]}。"""
    for relative, text in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    edges = extract_observed(tmp_path).edges
    return {key: [(evidence.file, evidence.line, evidence.statement) for evidence in values] for key, values in edges.items()}


def pad(modules: list[str]) -> dict[str, str]:
    """给每个一级目录放一个最少的 Java 文件，让它成为可被 import 的内部模块。"""
    return {f"{module}/Placeholder.java": f"package {module};\n" for module in modules}


# ---- 用例 1：词法级提取 ----


@pytest.mark.parametrize(
    ("statement", "imported", "static"),
    [
        ("import billing.CalcService;", "billing.CalcService", False),
        ("import static invoice.NumberSeq.next;", "invoice.NumberSeq.next", True),
        ("import common.*;", "common.*", False),
        ("import static common.Money.*;", "common.Money.*", True),
        ("import a.b.c.d.Deep;", "a.b.c.d.Deep", False),
    ],
)
def test_supported_import_forms(statement, imported, static):
    text = f"package x;\n\n{statement}\n"

    found = extract_java_imports(text)

    assert [(item.imported, item.static) for item in found] == [(imported, static)]
    assert found[0].line == 3


def test_lookalikes_in_comments_strings_and_text_blocks_are_ignored():
    text = '''package x;

// import ghost.LineComment;
/* import ghost.BlockComment; */
/** import ghost.Javadoc; */
import real.One;
class C {
    String a = "import ghost.InString;";
    String b = "import \\" escaped; import ghost.AfterEscape;";
    char c = '"';
    char d = '\\'';
    String e = """
        import ghost.InTextBlock;
        """;
    String f = "text with // not a comment: import ghost.Slashes;";
    String g = /* mid-line */ "import ghost.AfterInlineComment;";
    // import ghost.AfterTextBlock;
}
import real.Two;
'''

    found = extract_java_imports(text)

    assert [item.imported for item in found] == ["real.One", "real.Two"]
    assert found[0].line == 6
    assert found[1].line == 19


def test_package_declaration_is_extracted_and_ignores_lookalikes():
    text = 'package com.example.ledger;\n// package ghost;\nclass C { String s = "package ghost.in.string;"; }\n'

    assert extract_java_package(text) == "com.example.ledger"
    assert extract_java_package("class NoPackage {}\n") is None


@pytest.mark.parametrize(
    ("imported", "expected"),
    [
        ("billing.CalcService", "billing"),
        ("billing.internal.Helper", "billing"),  # 子包仍归一级模块
        ("billing.*", "billing"),
        ("java.util.List", None),
        ("javax.annotation.PostConstruct", None),
        ("jakarta.inject.Singleton", None),
        ("org.springframework.stereotype.Service", None),
        ("com.google.common.collect.Lists", None),
        ("billingx.Other", None),  # 前缀相似但不是同一个一级目录
    ],
)
def test_only_top_level_source_directories_are_internal(imported, expected):
    assert resolve_java_import(imported, {"billing", "invoice"}) == expected


def test_line_numbers_survive_block_comments_and_text_blocks(tmp_path):
    text = '''package x;
/* 多行块注释
   第二行
   第三行 */
import billing.One;
String block = """
line 1
line 2
""";
import billing.Two;
'''

    found = extract_java_imports(text)

    assert [(item.imported, item.line) for item in found] == [("billing.One", 5), ("billing.Two", 10)]


def test_same_module_imports_are_not_cross_module_edges(tmp_path):
    files = {
        **pad(["billing"]),
        "billing/Api.java": "package billing;\nimport billing.Service;\nimport billing.internal.Helper;\n",
    }

    assert scan(tmp_path, files) == {}


def test_wildcard_import_into_a_module_without_sources_is_not_a_dependency(tmp_path):
    # 目标目录不存在任何源码：它不是内部模块，import 也不构成对它的依赖
    files = {"billing/Api.java": "package billing;\nimport ghost.*;\n"}

    assert scan(tmp_path, files) == {}


@pytest.mark.parametrize(
    ("source", "fragment"),
    [
        ('package x;\n/* never closed\n', "块注释没有闭合"),
        ('package x;\nString s = "never closed;\n', "字符串字面量没有闭合"),
        ("package x;\nchar c = 'a;\n", "字符字面量没有闭合"),
        ('package x;\nString s = """\nnever closed\n', "文本块没有闭合"),
    ],
)
def test_unterminated_constructs_fail_loudly(source, fragment):
    with pytest.raises(Exception, match=fragment):
        extract_java_imports(source, "Broken.java")


def test_non_utf8_source_fails_loudly(tmp_path):
    (tmp_path / "billing").mkdir()
    (tmp_path / "billing" / "Bad.java").write_bytes(b"package billing;\n// \xff\xfe\n")

    with pytest.raises(Exception, match="UTF-8"):
        extract_observed(tmp_path)


def test_java_types_are_not_scanned_by_the_typescript_extractor(tmp_path):
    """同一棵树里 Java 与 TS 并存：各走各的提取器，不互相误读。"""
    files = {
        "billing/Api.java": "package billing;\nimport invoice.Invoice;\n",
        "billing/ui.ts": 'import { x } from "../invoice/invoice";\n',
        "invoice/Invoice.java": "package invoice;\n",
        "invoice/invoice.ts": "export const x = 1;\n",
    }

    edges = scan(tmp_path, files)

    assert set(edges) == {("billing", "invoice")}
    assert len(edges[("billing", "invoice")]) == 2  # Java 与 TS 各一条证据


# ---- 多段包前缀与内联全限定名（v0.1.1 阻断修复） ----


def test_multi_segment_package_prefix_maps_imports_to_modules(tmp_path):
    """真实 Java 风格包名 ``com.example.shop.<module>`` 应映射到一级目录模块。"""
    files = {
        "orders/OrderService.java": (
            "package com.example.shop.orders;\n"
            "import com.example.shop.payments.PaymentGateway;\n"
            "class OrderService { PaymentGateway gateway; }\n"
        ),
        "payments/PaymentGateway.java": "package com.example.shop.payments;\nclass PaymentGateway {}\n",
    }

    edges = scan(tmp_path, files)

    assert set(edges) == {("orders", "payments")}
    assert [(line, statement) for _, line, statement in edges[("orders", "payments")]] == [
        (2, "import com.example.shop.payments.PaymentGateway;")
    ]


def test_multi_segment_static_and_wildcard_imports_are_resolved(tmp_path):
    files = {
        "catalog/Catalog.java": (
            "package com.example.shop.catalog;\n"
            "import static com.example.shop.shared.Money.of;\n"
            "import com.example.shop.shared.*;\n"
            "import com.example.shop.Application;\n"
            "class Catalog {}\n"
        ),
        "shared/Money.java": "package com.example.shop.shared;\nclass Money {}\n",
        "Application.java": "package com.example.shop;\nclass Application {}\n",
    }

    edges = scan(tmp_path, files)

    assert set(edges) == {("catalog", "shared")}
    assert [statement for _, _, statement in edges[("catalog", "shared")]] == [
        "import static com.example.shop.shared.Money.of;",
        "import com.example.shop.shared.*;",
    ]


def test_inline_fqn_reference_without_import_is_a_dependency(tmp_path):
    """没有 import、直接写全限定名的引用也必须是真实依赖。"""
    files = {
        "orders/OrderService.java": (
            "package com.example.shop.orders;\n"
            "class OrderService {\n"
            "    com.example.shop.billing.InvoiceHelper helper = null;\n"
            "    void run() { com.example.shop.billing.InvoiceHelper.create(helper); }\n"
            "}\n"
        ),
        "billing/InvoiceHelper.java": "package com.example.shop.billing;\nclass InvoiceHelper {}\n",
    }

    edges = scan(tmp_path, files)

    assert set(edges) == {("orders", "billing")}
    assert [(line, statement) for _, line, statement in edges[("orders", "billing")]] == [
        (3, "com.example.shop.billing.InvoiceHelper"),
        (4, "com.example.shop.billing.InvoiceHelper.create"),
    ]


def test_inline_fqn_lookalikes_in_comments_javadoc_and_strings_are_ignored(tmp_path):
    files = {
        "orders/OrderService.java": (
            "package com.example.shop.orders;\n"
            "// com.example.shop.billing.CommentOnly\n"
            "/** {@link com.example.shop.billing.JavadocOnly} */\n"
            "/* com.example.shop.billing.BlockOnly */\n"
            'class OrderService { String s = "com.example.shop.billing.StringOnly"; }\n'
        ),
        "billing/Billing.java": "package com.example.shop.billing;\nclass Billing {}\n",
    }

    assert scan(tmp_path, files) == {}


def test_inline_fqn_in_the_same_module_is_not_a_cross_module_edge(tmp_path):
    files = {
        "orders/OrderService.java": (
            "package com.example.shop.orders;\n"
            "class OrderService { com.example.shop.orders.Internal internal; }\n"
        ),
    }

    assert scan(tmp_path, files) == {}


def test_package_prefix_inference_handles_nested_directories(tmp_path):
    files = [
        tmp_path / "orders" / "OrderService.java",
        tmp_path / "orders" / "web" / "OrderController.java",
        tmp_path / "shared" / "Money.java",
    ]
    for path, text in zip(
        files,
        [
            "package com.example.shop.orders;\nclass OrderService {}\n",
            "package com.example.shop.orders.web;\nclass OrderController {}\n",
            "package com.example.shop.shared;\nclass Money {}\n",
        ],
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    assert infer_java_package_prefixes(files, tmp_path) == ("com.example.shop",)


def test_single_segment_packages_keep_working_without_inferred_prefix():
    assert infer_java_package_prefixes([], Path(".")) == ()
    assert resolve_java_import("billing.CalcService", {"billing", "invoice"}) == "billing"
    assert resolve_java_import("com.example.shop.orders.OrderService", {"orders"}, ("com.example.shop",)) == "orders"
    assert resolve_java_import("com.example.shop.Application", {"orders"}, ("com.example.shop",)) is None


def test_crlf_line_endings_do_not_shift_line_numbers(tmp_path):
    source = "package billing;\r\n\r\nimport billing.One;\r\n"
    files = {**pad(["billing"]), "billing/Api.java": source}

    assert scan(tmp_path, files) == {}  # 同模块 import 不记边
    direct = extract_java_imports(source)
    assert [(item.imported, item.line) for item in direct] == [("billing.One", 3)]


# ---- 用例 2：夹具基线 ----


def test_fixture_baseline_has_no_drift_with_valid_evidence():
    code, report = run_json(FIXTURE, model_of(FIXTURE))

    assert code == 0
    assert report["has_drift"] is False
    assert report["undeclared_dependency"] == []
    assert report["missing_in_code"] == []
    assert report["modules"] == ["billing", "invoice", "ledger", "shared"]
    assert {(edge["source"], edge["target"]) for edge in report["matched"]} == EXPECTED_EDGES
    assert report["summary"] == {
        "declared": 5,
        "observed": 5,
        "matched": 5,
        "undeclared_dependency": 0,
        "missing_in_code": 0,
    }
    for edge in report["matched"]:
        assert edge["declared"] and edge["observed"]
        for evidence in edge["observed"]:
            # 证据落在来源模块的 Java 文件里，指向真实存在的 import，且 import 的是目标模块
            assert evidence["file"].startswith(edge["source"] + "/") and evidence["file"].endswith(".java")
            assert evidence["imported"].split(".")[0] == edge["target"]
            line = (FIXTURE / evidence["file"]).read_text(encoding="utf-8").splitlines()[evidence["line"] - 1]
            assert line.strip().startswith("import ") and evidence["statement"] in line
    # 禁止依赖在基线中不存在
    assert ("ledger", "invoice") not in {(edge["source"], edge["target"]) for edge in report["matched"]}
    assert ("invoice", "ledger") not in {(edge["source"], edge["target"]) for edge in report["matched"]}


def test_fixture_contains_lookalikes_that_are_not_counted():
    """夹具自带的注释 / 字符串 / 文本块陷阱必须不产生证据。"""
    statement = (FIXTURE / "billing" / "Statement.java").read_text(encoding="utf-8")
    assert "import ledger.JournalEntry;" in statement  # 陷阱确实存在
    graph = extract_observed(FIXTURE)
    # billing -> ledger 的每条证据都必须指向真实的 import 行，而不是注释 / 字符串 / 文本块
    for evidence in graph.edges[("billing", "ledger")]:
        assert evidence.file != "billing/Statement.java" or evidence.line == 6
    (statement_evidence,) = [item for item in graph.edges[("billing", "ledger")] if item.file == "billing/Statement.java"]
    assert statement_evidence.statement == "import ledger.Balance;"


# ---- 用例 3：注入违规依赖（全量 + 增量） ----


def test_injected_ledger_to_invoice_is_caught_by_full_and_incremental(tmp_path):
    repo = copy_fixture(tmp_path)
    target = repo / "ledger" / "Ledger.java"
    lines = target.read_text(encoding="utf-8").splitlines(keepends=True)
    first_import = next(index for index, line in enumerate(lines) if re.match(r"import\b", line))
    lines.insert(first_import, "import invoice.Invoice;\n")
    target.write_text("".join(lines), encoding="utf-8")
    injected_line = first_import + 1

    code, report = run_json(repo, model_of(repo))

    assert code == 2
    assert report["has_drift"] is True
    assert [(edge["source"], edge["target"]) for edge in report["undeclared_dependency"]] == [("ledger", "invoice")]
    (evidence,) = report["undeclared_dependency"][0]["observed"]
    assert (evidence["file"], evidence["line"], evidence["statement"]) == (
        "ledger/Ledger.java",
        injected_line,
        "import invoice.Invoice;",
    )
    # 行号直接对着源码核对
    assert target.read_text(encoding="utf-8").splitlines()[evidence["line"] - 1].strip() == "import invoice.Invoice;"
    # 精确性：原有 5 条边仍然 matched，没有误报 missing_in_code
    assert {(edge["source"], edge["target"]) for edge in report["matched"]} == EXPECTED_EDGES
    assert report["missing_in_code"] == []


def test_injected_violation_is_caught_by_changed_files_mode(tmp_path):
    repo = copy_fixture(tmp_path)
    target = repo / "ledger" / "Ledger.java"
    target.write_text(
        target.read_text(encoding="utf-8").replace("package ledger;\n", "package ledger;\n\nimport invoice.Invoice;\n", 1),
        encoding="utf-8",
    )

    code, report = run_json(repo, model_of(repo), "--changed-files", str(target))

    assert code == 2
    assert report["scope"] == "incremental"
    assert report["checked_modules"] == ["ledger"]
    assert [(edge["source"], edge["target"]) for edge in report["undeclared_dependency"]] == [("ledger", "invoice")]
    (evidence,) = report["undeclared_dependency"][0]["observed"]
    assert (evidence["file"], evidence["line"]) == ("ledger/Ledger.java", 3)


# ---- 用例 4：删除跨模块依赖 ----


def test_removed_ledger_to_shared_dependency_is_reported_as_missing(tmp_path):
    repo = copy_fixture(tmp_path)
    target = repo / "ledger" / "Balance.java"
    kept = [line for line in target.read_text(encoding="utf-8").splitlines(keepends=True) if "import shared.Money;" not in line]
    assert len(kept) < len(target.read_text(encoding="utf-8").splitlines(keepends=True))
    target.write_text("".join(kept), encoding="utf-8")

    code, report = run_json(repo, model_of(repo))

    assert code == 2
    assert [(edge["source"], edge["target"]) for edge in report["missing_in_code"]] == [("ledger", "shared")]
    (declaration,) = report["missing_in_code"][0]["declared"]
    assert declaration["source"] == "minibilling.ledger.balance"
    assert declaration["target"] == "minibilling.shared.money"
    assert report["missing_in_code"][0]["observed"] == []
    # 精确性：没有牵连出 undeclared_dependency
    assert report["undeclared_dependency"] == []
    assert {(edge["source"], edge["target"]) for edge in report["matched"]} == EXPECTED_EDGES - {("ledger", "shared")}


# ---- 用例 5：同模块内重命名 / 重构不误报 ----


def test_rename_within_a_module_does_not_report_drift(tmp_path):
    """ledger 模块内把 Balance 改名为 AccountBalance：只有 ledger 自身的文件变了，跨模块边不变。"""
    repo = copy_fixture(tmp_path)
    (repo / "ledger" / "Balance.java").rename(repo / "ledger" / "AccountBalance.java")
    for path in (repo / "ledger").glob("*.java"):
        path.write_text(path.read_text(encoding="utf-8").replace("ledger.Balance", "ledger.AccountBalance"), encoding="utf-8")

    code, report = run_json(repo, model_of(repo))

    assert code == 0
    assert report["undeclared_dependency"] == []
    assert report["missing_in_code"] == []
    assert {(edge["source"], edge["target"]) for edge in report["matched"]} == EXPECTED_EDGES


def test_rewriting_a_file_without_changing_imports_is_not_drift(tmp_path):
    """同模块内改实现（加方法、加注释、改字符串），import 不变：全量与增量都不得误报。"""
    repo = copy_fixture(tmp_path)
    target = repo / "invoice" / "InvoiceRepository.java"
    text = target.read_text(encoding="utf-8")
    text = text.replace("private final List<Invoice> invoices = new ArrayList<>();", "// import ledger.Ledger;\n    private final List<Invoice> invoices = new ArrayList<>();\n    String help = \"import ledger.Ledger;\";")
    target.write_text(text, encoding="utf-8")

    full_code, full = run_json(repo, model_of(repo))
    incremental_code, incremental = run_json(repo, model_of(repo), "--changed-files", str(target))

    assert (full_code, incremental_code) == (0, 0)
    for report in (full, incremental):
        assert report["undeclared_dependency"] == []
        assert report["missing_in_code"] == []
    assert incremental["scope"] == "incremental"
    assert incremental["checked_modules"] == ["invoice"]
