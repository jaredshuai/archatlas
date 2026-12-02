"""TS/JS 依赖提取的单元测试：语句写法、假阳性过滤、说明符解析与失步报错。

每个用例在临时目录里现搭一棵最小源码树，直接调用 extract_observed，不经过 CLI。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from spikes.drift_checker.js_imports import SourceError, extract_js_imports
from spikes.drift_checker.observed import extract_observed

REPO_ROOT = Path(__file__).resolve().parents[1]
MONEY_IMPORT = "import { money } from '../shared/money'"


def imports_of(source: str) -> list[tuple[int, str]]:
    return [(item.line, item.statement) for item in extract_js_imports(source)]


def make_tree(tmp_path: Path, files: dict[str, str]) -> Path:
    """在临时目录里搭一棵源码树，返回它的根目录。"""
    root = tmp_path / "web"
    for relative, text in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return root


def scan(tmp_path: Path, files: dict[str, str]) -> dict[tuple[str, str], list[tuple[str, int, str]]]:
    """搭一棵源码树并全量提取，返回 {(来源模块, 目标模块): [(文件, 行号, 语句原文切片)]}。"""
    return {
        key: [(evidence.file, evidence.line, evidence.statement) for evidence in evidences]
        for key, evidences in extract_observed(make_tree(tmp_path, files)).edges.items()
    }


@pytest.mark.parametrize(
    ("source", "statement"),
    [
        ("import { money } from '../shared/money';", MONEY_IMPORT),
        ("import money from '../shared/money';", "import money from '../shared/money'"),
        ("import * as shared from '../shared/money';", "import * as shared from '../shared/money'"),
        ("import money, { Money } from '../shared/money';", "import money, { Money } from '../shared/money'"),
        ("import { money, type Money } from '../shared/money';", "import { money, type Money } from '../shared/money'"),
        ("import type { Money } from '../shared/money';", "import type { Money } from '../shared/money'"),
        ("import type Money from '../shared/money';", "import type Money from '../shared/money'"),
        ("import '../shared/polyfill';", "import '../shared/polyfill'"),
        (
            "import {\n  money,\n  type Money,\n} from '../shared/money';",
            "import { money, type Money, } from '../shared/money'",
        ),
        ("export { money } from '../shared/money';", "export { money } from '../shared/money'"),
        ("export * from '../shared/money';", "export * from '../shared/money'"),
        ("export * as shared from '../shared/money';", "export * as shared from '../shared/money'"),
        ("export type { Money } from '../shared/money';", "export type { Money } from '../shared/money'"),
        ("export { money, type Money } from '../shared/money';", "export { money, type Money } from '../shared/money'"),
        ("const module = await import('../shared/money');", "import('../shared/money'"),
        ("import('../shared/money').then((module) => module.money);", "import('../shared/money'"),
        ("import ( '../shared/money' );", "import ( '../shared/money'"),  # 切片到说明符为止，不含右括号
        ("const shared = require('../shared/money');", "require('../shared/money'"),
        ('const shared = require("../shared/money");', 'require("../shared/money"'),
        ("const path = require.resolve('../shared/money');", "require.resolve('../shared/money'"),
        ("import shared = require('../shared/money');", "require('../shared/money'"),
        ("const shared = import(`../shared/money`);", "import(`../shared/money`"),  # 不含插值的模板字面量
        (
            "import /* 内联注释 */ { money } from '../shared/money';",
            "import /* 内联注释 */ { money } from '../shared/money'",  # 原文切片保留注释
        ),
    ],
)
def test_supported_statement_forms(source, statement):
    assert imports_of(source) == [(1, statement)]


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("// import { money } from '../shared/money';", id="line-comment"),
        pytest.param("/* import('../shared/money') */", id="block-comment"),
        pytest.param("/*\n  export * from '../shared/money'\n*/", id="multiline-block-comment"),
        pytest.param("const help = 'import(\"../shared/money\")';", id="single-quoted-string"),
        pytest.param('const help = "export * from \'../shared/money\'";', id="double-quoted-string"),
        pytest.param("const help = `require('../shared/money')`;", id="template-text"),
        pytest.param("const help = `load ${name} then import('../shared/money')`;", id="template-with-expression"),
        pytest.param("const pattern = /import\\('(.*)'\\)/;", id="regex-literal"),
        pytest.param("const slashes = /\\/\\//.test(value);", id="regex-containing-slashes"),
        pytest.param("import.meta.url;", id="import-meta"),
        pytest.param("module.import('../shared/money');", id="property-named-import"),
        pytest.param("module.require('../shared/money');", id="property-named-require"),
        pytest.param("module.export('../shared/money');", id="property-named-export"),
        pytest.param("export function from(address) {}", id="from-as-parameter"),
        pytest.param("export const load = (name) => name;", id="export-without-from"),
        pytest.param("export default class Loader {\n  from = '../shared/money';\n}", id="class-member-named-from"),
        pytest.param("class Config {\n  import = '../shared/money';\n}", id="class-member-named-import"),
        pytest.param("const keywords = { import: '../shared/money', export: '../shared/money' };", id="object-keys"),
        pytest.param("const dynamic = import(moduleName);", id="dynamic-import-of-variable"),
        pytest.param("const dynamic = require(moduleName);", id="require-of-variable"),
        pytest.param("import shared = load('../shared/money');", id="import-equals-with-other-function"),
        pytest.param("export declare function load(name: string): void;", id="ambient-declaration"),
    ],
)
def test_lookalikes_are_ignored(source):
    assert imports_of(source) == []


def test_exported_class_body_does_not_leak_into_the_next_statement(tmp_path):
    """export class 的子句扫描必须在类体结束处停下，不能把后面的 import 记到 export 的行号上。"""
    source = "export abstract class Store {\n  find(key: string) {}\n}\n" + MONEY_IMPORT + ";\n"
    edges = scan(tmp_path, {"checkout/cart.ts": source, "shared/money.ts": ""})

    assert edges == {("checkout", "shared"): [("checkout/cart.ts", 4, MONEY_IMPORT)]}


def test_division_is_not_mistaken_for_a_regex_literal():
    source = (
        "const half = total / 2;\n"
        "const ratio = (width / height) / scale;\n"
        "const density = items.length / area;\n"
        f"{MONEY_IMPORT};\n"
    )
    assert imports_of(source) == [(4, MONEY_IMPORT)]


def test_regex_literal_does_not_swallow_code_on_the_same_line():
    source = "const quotes = /[\"']/g; " + MONEY_IMPORT + ";"
    assert imports_of(source) == [(1, MONEY_IMPORT)]


def test_code_inside_template_expressions_is_scanned():
    source = "const label = `loader: ${typeof import('../shared/money')}`;"
    assert imports_of(source) == [(1, "import('../shared/money'")]


def test_relative_specifiers_do_not_need_the_target_file_to_exist(tmp_path):
    edges = scan(
        tmp_path,
        {
            "checkout/cart.ts": (
                f"{MONEY_IMPORT};\n"
                "import { pay } from './payment';\n"
                "import x from '../../outside/lib';\n"
                "import y from '../root';\n"
                "import z from '../shared/missing';\n"
            ),
            "checkout/payment.ts": "export const pay = 1;\n",
            "shared/money.ts": "export const money = 1;\n",
            "root.ts": "export const y = 1;\n",
        },
    )

    # 模块内部的 ./payment 不算；越出仓库的不算；指向根目录散文件的不算；
    # 目标文件不存在但 shared 目录下有源码的那一条照算：observed 记录的是「代码写了什么」
    assert set(edges) == {("checkout", "shared")}
    assert edges[("checkout", "shared")] == [
        ("checkout/cart.ts", 1, MONEY_IMPORT),
        ("checkout/cart.ts", 5, "import z from '../shared/missing'"),
    ]


def test_relative_specifier_into_a_module_without_sources_is_not_a_dependency(tmp_path):
    """目标目录里一个源码文件都没有（比如被整个删掉）时，这条 import 不再构成对它的依赖。"""
    edges = scan(tmp_path, {"checkout/cart.ts": "import { money } from '../gone/money';\n"})

    assert edges == {}


def test_bare_specifiers_only_match_top_level_source_directories(tmp_path):
    edges = scan(
        tmp_path,
        {
            "checkout/cart.ts": (
                "import { money } from 'shared/money';\n"
                "import React from 'react';\n"
                "import x from '@scope/shared/money';\n"
                "import fs from 'node:fs';\n"
                "import z from 'nothere/thing';\n"
            ),
            "shared/money.ts": "export const money = 1;\n",
        },
    )

    assert edges == {("checkout", "shared"): [("checkout/cart.ts", 1, "import { money } from 'shared/money'")]}


def test_query_suffixes_are_stripped_before_resolution(tmp_path):
    edges = scan(tmp_path, {"checkout/cart.ts": "import logo from '../shared/logo.svg?url';\n", "shared/x.ts": ""})

    assert edges == {("checkout", "shared"): [("checkout/cart.ts", 1, "import logo from '../shared/logo.svg?url'")]}


@pytest.mark.parametrize("name", ["a.ts", "a.tsx", "a.js", "a.jsx", "a.mjs", "a.cjs"])
def test_all_js_family_extensions_are_scanned(tmp_path, name):
    statement = "const { money } = require('../shared/money');"
    edges = scan(tmp_path, {f"checkout/{name}": statement + "\n", "shared/money.ts": ""})

    assert edges == {("checkout", "shared"): [(f"checkout/{name}", 1, "require('../shared/money'")]}


def test_line_numbers_survive_comments_and_multiline_statements(tmp_path):
    source = "// lead comment\n/*\n * block comment\n */\nimport {\n  money,\n} from '../shared/money';\n"
    edges = scan(tmp_path, {"checkout/cart.ts": source, "shared/money.ts": ""})

    assert edges == {("checkout", "shared"): [("checkout/cart.ts", 5, "import { money, } from '../shared/money'")]}


def test_python_and_typescript_are_scanned_in_the_same_tree(tmp_path):
    edges = scan(
        tmp_path,
        {
            "orders/service.py": "from payments.gateway import PaymentGateway\n",
            "payments/gateway.py": "",
            "checkout/cart.ts": MONEY_IMPORT + ";\n",
            "shared/money.ts": "",
        },
    )

    assert set(edges) == {("orders", "payments"), ("checkout", "shared")}
    assert edges[("orders", "payments")] == [("orders/service.py", 1, "from payments.gateway import PaymentGateway")]


def test_incremental_scan_only_reads_the_selected_modules(tmp_path):
    root = make_tree(
        tmp_path,
        {"checkout/cart.ts": MONEY_IMPORT + ";\n", "orders/api.py": "x = [\n", "shared/money.ts": ""},
    )

    # orders/api.py 故意写坏：增量模式不读它，所以不应因为它的语法错误而失败
    edges = extract_observed(root, source_modules={"checkout"}).edges

    assert set(edges) == {("checkout", "shared")}
    with pytest.raises(SyntaxError):
        extract_observed(root)


@pytest.mark.parametrize(
    ("source", "line"),
    [
        pytest.param("const s = 'abc\n", 1, id="unterminated-string"),
        pytest.param("const ok = 1;\nconst s = 'oops\n", 2, id="unterminated-string-later"),
        pytest.param("/* never closed", 1, id="unterminated-block-comment"),
        pytest.param("const t = `abc", 1, id="unterminated-template"),
        pytest.param("const t = `a${x", 1, id="unterminated-template-expression"),
    ],
)
def test_unterminated_constructs_fail_loudly(source, line):
    with pytest.raises(SourceError, match=rf"cart\.ts:{line}:"):
        extract_js_imports(source, "cart.ts")


def test_non_utf8_source_fails_loudly(tmp_path):
    root = tmp_path / "web"
    (root / "checkout").mkdir(parents=True)
    (root / "checkout" / "cart.ts").write_bytes(MONEY_IMPORT.encode() + b";\n\xff\xfe")

    with pytest.raises(SourceError, match="UTF-8"):
        extract_observed(root)


def test_typescript_fixture_baseline_has_no_drift_with_valid_evidence():
    fixture = REPO_ROOT / "examples" / "mini-web"
    process = subprocess.run(
        [
            sys.executable,
            "-m",
            "spikes.drift_checker",
            "--repo",
            str(fixture),
            "--model",
            str(fixture / "arch" / "model.c4"),
            "--format",
            "json",
        ],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert process.returncode == 0, process.stderr
    report = json.loads(process.stdout)
    assert report["scope"] == "full"
    assert report["modules"] == ["account", "catalog", "checkout", "shared"]
    assert report["undeclared_dependency"] == []
    assert report["missing_in_code"] == []
    assert {(edge["source"], edge["target"]) for edge in report["matched"]} == {
        ("account", "shared"),
        ("catalog", "shared"),
        ("checkout", "account"),
        ("checkout", "catalog"),
        ("checkout", "shared"),
    }
    for edge in report["matched"]:
        assert edge["declared"] and edge["observed"]
        for evidence in edge["observed"]:
            assert evidence["file"].split("/")[0] == edge["source"]
            # 行号直接对着源码核对：单行语句的切片以该行（去掉分号）为前缀，多行语句以该行为前缀
            line = (fixture / evidence["file"]).read_text(encoding="utf-8").splitlines()[evidence["line"] - 1]
            assert evidence["statement"].startswith(line.strip()) or evidence["statement"] in line
            assert evidence["imported"].split("/", 1)[0] == edge["target"]


def test_spaced_division_does_not_swallow_same_line_import_or_comment():
    assert imports_of("const x = a / b; import('../shared/money'); const y = c / d;") == [
        (1, "import('../shared/money'")
    ]
    assert imports_of("const x = a / b; // import { m } from '../shared/money'") == []


def test_spaced_keyword_before_regex_is_still_treated_as_regex():
    assert imports_of(r"return /import '..\/shared\/money'/;") == []


@pytest.mark.parametrize(
    "source",
    [
        "import $ from '../shared/money';",
        "import { $foo } from '../shared/money';",
    ],
)
def test_dollar_prefixed_identifiers_are_extracted(source):
    assert imports_of(source) == [(1, source[:-1])]


def test_crlf_string_continuation_does_not_break_following_import():
    source = "const s = 'hello \\\r\nworld';\r\n" + MONEY_IMPORT + ";\r\n"
    assert imports_of(source) == [(3, MONEY_IMPORT)]


def test_dotted_js_top_level_directory_keeps_full_module_name(tmp_path):
    edges = scan(
        tmp_path,
        {
            "checkout/app.ts": "import { routes } from '../api.v1/routes';\n",
            "api.v1/routes.ts": "export const routes = [];\n",
        },
    )
    assert edges == {("checkout", "api.v1"): [("checkout/app.ts", 1, "import { routes } from '../api.v1/routes'")]}
