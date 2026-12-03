"""六类确定性架构理解任务的定义与标准答案校验器。

每个任务对一个夹具（repo + model）给出：
- ``question``：任务描述；
- ``expected``：由 drift_checker 确定性计算出的标准答案（不是手写的）；
- ``check(answer)``：答案校验器，返回 (是否正确, 说明)。

标准答案全部由程序从夹具现状计算，不手填数字；任务 5 / 6 的夹具是临时副本，
注入 / 删除依赖后再计算答案，答案与副本内容严格一致。
"""
from __future__ import annotations

import ast
import re
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from archatlas.drift_checker.model import load_declared
from archatlas.drift_checker.observed import extract_observed
from archatlas.drift_checker.report import reconcile


@dataclass(frozen=True)
class Fixture:
    """一个待评测的夹具：源码目录 + LikeC4 模型。"""

    name: str
    repo: Path
    model: Path

    def report(self) -> dict[str, Any]:
        declared = load_declared(self.model, self.repo)
        observed = extract_observed(self.repo)
        return reconcile(self.repo.as_posix(), self.model.as_posix(), declared, observed).to_dict()


@dataclass(frozen=True)
class Task:
    """一类架构理解任务。"""

    id: str
    title: str
    question: str
    fixture: Fixture
    expected: dict[str, Any]
    check: Callable[[Any], tuple[bool, str]]
    drift_task: bool = False  # 是否为漂移检出任务（任务 5 / 6）


# ---- 夹具构造 ----


def fixture(name: str, root: Path) -> Fixture:
    return Fixture(name, root, root / "arch" / "model.c4")


def copy_with_violation(source: Path, target: Path, file: str, statement: str) -> Fixture:
    """复制夹具并在 ``file`` 的 import 区插入一条越界 import（Python 用 ast 定位最后一条 import 之后；TS 插在第一条 import 之前）。"""
    repo = target / source.name
    shutil.copytree(source, repo, ignore=shutil.ignore_patterns("__pycache__"))
    path = repo / file
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    if file.endswith(".py"):
        tree = ast.parse(path.read_bytes())
        last_import = max(node.end_lineno for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom)))
        lines.insert(last_import, statement + "\n")
    else:
        first_import = next(index for index, line in enumerate(lines) if re.match(r"^\s*(import|export)\b", line))
        lines.insert(first_import, statement + "\n")
    path.write_text("".join(lines), encoding="utf-8")
    return fixture(source.name, repo)


def copy_with_removal(source: Path, target: Path, file: str, function: str) -> Fixture:
    """复制夹具并整块删除 ``file`` 里名为 ``function`` 的函数（连同其体内的 import）。"""
    repo = target / source.name
    shutil.copytree(source, repo, ignore=shutil.ignore_patterns("__pycache__"))
    path = repo / file
    tree = ast.parse(path.read_bytes())
    functions = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == function]
    if len(functions) != 1:
        raise ValueError(f"expected exactly one function {function!r} in {file}")
    function_node = functions[0]
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    del lines[function_node.lineno - 1 : function_node.end_lineno]
    path.write_text("".join(lines), encoding="utf-8")
    return fixture(source.name, repo)


# ---- 校验器 ----


def _as_set(value: Any) -> set[tuple[str, str]]:
    if not isinstance(value, list):
        raise ValueError("答案应为列表")
    result = set()
    for item in value:
        if isinstance(item, dict) and "source" in item and "target" in item:
            result.add((item["source"], item["target"]))
        elif isinstance(item, (list, tuple)) and len(item) == 2:
            result.add((str(item[0]), str(item[1])))
        else:
            raise ValueError(f"无法识别的边格式：{item!r}")
    return result


def check_module_list(expected: list[str]) -> Callable[[Any], tuple[bool, str]]:
    def check(answer: Any) -> tuple[bool, str]:
        if not isinstance(answer, list):
            names: set[str] = set()
        else:
            names = set()
            for item in answer:
                if isinstance(item, str):
                    names.add(item)
                elif isinstance(item, dict) and isinstance(item.get("name"), str):
                    names.add(item["name"])
                else:
                    return False, "模块列表包含无法识别的条目"
        if names == set(expected):
            return True, ""
        missing = sorted(set(expected) - names)
        extra = sorted(names - set(expected))
        return False, f"缺少 {missing}；多出 {extra}"

    return check


def check_edges(expected: dict[str, list[tuple[str, str]]]) -> Callable[[Any], tuple[bool, str]]:
    """答案应含 outgoing / incoming 两组边；允许只给边的列表（顺序不限）。"""

    def check(answer: Any) -> tuple[bool, str]:
        if isinstance(answer, dict):
            outgoing = _as_set(answer.get("outgoing", []))
            incoming = _as_set(answer.get("incoming", []))
        else:
            outgoing = _as_set(answer)
            incoming = set()
        expected_out = set(expected["outgoing"])
        expected_in = set(expected["incoming"])
        if outgoing == expected_out and incoming == expected_in:
            return True, ""
        parts = []
        if outgoing != expected_out:
            parts.append(f"出边应为 {sorted(expected_out)}，实际 {sorted(outgoing)}")
        if incoming != expected_in:
            parts.append(f"入边应为 {sorted(expected_in)}，实际 {sorted(incoming)}")
        return False, "；".join(parts)

    return check


def check_evidence(expected: list[dict[str, Any]]) -> Callable[[Any], tuple[bool, str]]:
    """答案应为 [{file, line}]；给出该边任意一条真实证据即算对，行号直接对着源码核对。"""

    def check(answer: Any) -> tuple[bool, str]:
        items = answer if isinstance(answer, list) else [answer]
        expected_keys = {(item["file"], item["line"]) for item in expected}
        for item in items:
            if not isinstance(item, dict):
                continue
            file, line = item.get("file"), item.get("line")
            if (file, line) in expected_keys:
                return True, ""
            if isinstance(line, int) and file and (Path(check.source) / file).exists():  # type: ignore[attr-defined]
                actual = (Path(check.source) / file).read_text(encoding="utf-8").splitlines()[line - 1].strip()  # type: ignore[attr-defined]
                if (file, line) not in expected_keys:
                    return False, f"{file}:{line} 不是该依赖的证据（{actual!r}）"
        expected_text = ", ".join(f"{file}:{line}" for file, line in sorted(expected_keys))
        return False, f"应为以下任意一条：{expected_text}"

    return check


def check_drift(category: str, expected_edge: tuple[str, str], expected_file: str | None = None) -> Callable[[Any], tuple[bool, str]]:
    """答案应为 [{source, target, file?, line?}]；行号对着副本源码核对。"""

    def check(answer: Any) -> tuple[bool, str]:
        items = answer if isinstance(answer, list) else [answer]
        for item in items:
            if not isinstance(item, dict):
                continue
            if (item.get("source"), item.get("target")) != expected_edge:
                continue
            if expected_file is not None and item.get("file") != expected_file:
                continue
            if category == "undeclared_dependency":
                line = item.get("line")
                if not isinstance(line, int):
                    return False, f"缺少精确行号：{item!r}"
                actual = (Path(check.source) / item["file"]).read_text(encoding="utf-8").splitlines()[line - 1].strip()  # type: ignore[attr-defined]
                if actual.startswith(("import ", "from ")) and item.get("statement", actual) in actual:
                    return True, ""
                return False, f"{item['file']}:{line} 不是新增的越界 import：{actual!r}"
            return True, ""
        return False, f"没有报告 {expected_edge} 的 {category}"

    return check


# ---- 任务构造 ----


def build_tasks(examples: Path, scratch: Path) -> list[Task]:
    """对两个公开夹具各构造 6 类任务；任务 5 / 6 使用注入 / 删除后的临时副本。"""
    tasks: list[Task] = []
    shop = examples / "mini-shop"
    web = examples / "mini-web"

    for root, module, edge, edge_file, edge_statement, removal_file, removal_function, removal_edge in (
        (shop, "orders", ("orders", "payments"), "orders/service.py", "from payments.gateway import PaymentGateway", "orders/service.py", "_notify", ("orders", "notifications")),
        (web, "checkout", ("checkout", "catalog"), "checkout/cart.ts", "../catalog/pricing", "checkout/order.ts", None, ("checkout", "account")),
    ):
        report = fixture(root.name, root).report()
        modules = report["modules"]
        matched = {(edge_["source"], edge_["target"]) for edge_ in report["matched"]}
        suffix = ".py" if root.name == "mini-shop" else ".ts"

        # 1. 模块清单
        tasks.append(
            Task(
                id="modules",
                title="识别系统全部核心业务模块",
                question=f"列出 {root.name} 的全部一级业务模块（不含 arch/）",
                fixture=fixture(root.name, root),
                expected={"modules": modules},
                check=check_module_list(modules),
            )
        )

        # 2. 指定模块的出边与入边
        outgoing = sorted(target for source, target in matched if source == module)
        incoming = sorted(source for source, target in matched if target == module)
        tasks.append(
            Task(
                id="edges",
                title=f"查询 {module} 的全部跨模块出边与入边",
                question=f"{module} 模块依赖哪些模块？哪些模块依赖 {module}？（只看跨模块）",
                fixture=fixture(root.name, root),
                expected={"module": module, "outgoing": [(module, t) for t in outgoing], "incoming": [(s, module) for s in incoming]},
                check=check_edges({"outgoing": [(module, t) for t in outgoing], "incoming": [(s, module) for s in incoming]}),
            )
        )

        # 3. 定位某条关系的精确 file:line（该边可能有多条证据；答案是排序后的第一条，校验接受任意一条真实证据）
        edge_evidence = sorted(
            (e for e in next(e_ for e_ in report["matched"] if (e_["source"], e_["target"]) == edge)["observed"]),
            key=lambda e: (e["file"], e["line"]),
        )
        first = edge_evidence[0]
        tasks.append(
            Task(
                id="evidence",
                title=f"定位 {edge[0]} -> {edge[1]} 的精确源码证据",
                question=f"{edge[0]} -> {edge[1]} 这条依赖在代码里的精确 file:line 是什么？（给出任意一条即可）",
                fixture=fixture(root.name, root),
                expected={"edge": edge, "file": first["file"], "line": first["line"], "statement": first["statement"], "alternatives": len(edge_evidence)},
                check=check_evidence(edge_evidence),
            )
        )
        tasks[-1].check.__dict__["source"] = str(root)  # type: ignore[attr-defined]

        # 4. 影响面：修改 shared 后谁受直接影响
        affected = sorted(source for source, target in matched if target == "shared")
        tasks.append(
            Task(
                id="impact",
                title="影响面：修改 shared 后哪些模块受直接影响",
                question="如果修改 shared 模块的公共接口，哪些模块会受直接影响？（只看直接依赖 shared 的）",
                fixture=fixture(root.name, root),
                expected={"affected": affected},
                check=check_module_list(affected),
            )
        )

        # 5. 注入违规 → undeclared_dependency
        violation_file = "inventory/stock.py" if root.name == "mini-shop" else "catalog/search.ts"
        violation_statement = "from payments.gateway import PaymentGateway" if suffix == ".py" else 'import { CartService } from "../checkout/cart";'
        violation_edge = ("inventory", "payments") if suffix == ".py" else ("catalog", "checkout")
        violated = copy_with_violation(root, scratch / "violated", violation_file, violation_statement)
        violation_line = _line_of(violated.repo / violation_file, violation_statement)
        task5 = Task(
            id="undeclared",
            title="违规漂移检出：定位未声明依赖与代码行号",
            question=f"代码里新增了一条跨模块依赖但模型未声明。是哪条依赖？在哪一行？",
            fixture=violated,
            expected={"category": "undeclared_dependency", "edge": violation_edge, "file": violation_file, "line": violation_line},
            check=check_drift("undeclared_dependency", violation_edge, violation_file),
            drift_task=True,
        )
        task5.check.__dict__["source"] = str(violated.repo)  # type: ignore[attr-defined]
        tasks.append(task5)

        # 6. 删除依赖 → missing_in_code
        if removal_function is not None:
            removed = copy_with_removal(root, scratch / "removed", removal_file, removal_function)
        else:
            removed = _copy_with_ts_removal(root, scratch / "removed", removal_file, "../account/addresses")
        task6 = Task(
            id="missing",
            title="图纸过时检出：定位 missing_in_code",
            question="代码里删除了一条跨模块依赖但模型未更新。模型里哪条声明已经过时？",
            fixture=removed,
            expected={"category": "missing_in_code", "edge": removal_edge},
            check=check_drift("missing_in_code", removal_edge),
            drift_task=True,
        )
        task6.check.__dict__["source"] = str(removed.repo)  # type: ignore[attr-defined]
        tasks.append(task6)
    return tasks


def _line_of(path: Path, statement: str) -> int:
    for index, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if statement in line:
            return index
    raise ValueError(f"{statement!r} not found in {path}")


def _copy_with_ts_removal(source: Path, target: Path, file: str, specifier: str) -> Fixture:
    repo = target / source.name
    shutil.copytree(source, repo, ignore=shutil.ignore_patterns("__pycache__"))
    path = repo / file
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [line for line in lines if specifier not in line]
    if len(kept) == len(lines):
        raise ValueError(f"{specifier!r} not found in {file}")
    path.write_text("".join(kept), encoding="utf-8")
    return fixture(source.name, repo)
