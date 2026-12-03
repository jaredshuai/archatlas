"""两个可复现的执行策略：A 组裸扫描，B 组 Atlas 查询。

A 组（Naive Scan）模拟没有地图的 Agent：不知道模块边界，只能遍历源码树、逐个读入全文、
用正则找 import。每读一个文件就累计 files_read 与 chars_read；回答任何问题都要先把相关文件读一遍。

B 组（Atlas Query）通过 ``archatlas.atlas_mcp.server.handle_message`` 走真实 MCP 协议层调用三个只读工具，
统计 calls 与返回字符数。它**不读源码文件**——答案来自 drift_checker 已经解析好的结构化图谱。

诚实边界：B 组的准确与便宜来自「地图已经建好」这一前提；建图（解析 + 对账）的成本不计入 B 组，
因为那是地图维护的成本，不是查询的成本。详见 README。
"""
from __future__ import annotations

import ast
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from archatlas.atlas_mcp.server import handle_message
from archatlas.drift_checker.observed import list_source_files
from archatlas.drift_checker.report import EdgeReport, Report, reconcile
from archatlas.drift_checker.model import load_declared
from archatlas.drift_checker.observed import extract_observed

from .tasks import Task


@dataclass
class Metrics:
    """一次执行的量化指标。"""

    files_read: int = 0
    chars_read: int = 0
    calls: int = 0
    correct: bool | None = None
    note: str = ""


@dataclass
class StrategyResult:
    task_id: str
    fixture: str
    answer: Any
    correct: bool
    note: str
    files_read: int
    chars_read: int
    calls: int


# ---- A 组：裸扫描 ----


class NaiveScanner:
    """按目录遍历源码文件并正则搜索 import；每读一个文件都计入指标。"""

    def __init__(self, repo: Path) -> None:
        self.repo = repo
        self.metrics = Metrics()
        self._cache: dict[str, str] = {}

    def read(self, relative: str) -> str:
        if relative not in self._cache:
            text = (self.repo / relative).read_text(encoding="utf-8")
            self._cache[relative] = text
            self.metrics.files_read += 1
            self.metrics.chars_read += len(text)
        return self._cache[relative]

    def source_files(self) -> list[str]:
        return [path.relative_to(self.repo).as_posix() for path in list_source_files(self.repo)]

    def read_all(self) -> dict[str, str]:
        return {relative: self.read(relative) for relative in self.source_files()}

    def imports_of(self, text: str, suffix: str) -> list[tuple[str, str]]:
        """返回 (所在行号, 语句)；Python 用 ast，TS / Java 用正则。"""
        if suffix == ".py":
            tree = ast.parse(text)
            return [(node.lineno, ast.unparse(node)) for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))]
        return [(index, line.strip()) for index, line in enumerate(text.splitlines(), start=1) if re.match(r"^\s*(import|export)\b.*from\b|^\s*import\s+['\"]", line)]

    def module_of_import(self, statement: str, suffix: str, source_module: str, top_dirs: set[str]) -> str | None:
        """从 import 语句推断目标一级模块；推断不出就返回 None（裸扫描没有模型可问）。"""
        if suffix == ".py":
            match = re.match(r"from\s+([\w.]+)\s+import|import\s+([\w.]+)", statement)
            raw = (match.group(1) or match.group(2)) if match else None
            if not raw or raw.startswith("."):
                return source_module if raw else None  # 相对导入：同模块
            head = raw.split(".")[0]
            return head if head in top_dirs else None
        match = re.search(r"""from\s+['"]([^'"]+)['"]|import\s*\(\s*['"]([^'"]+)['"]""", statement)
        specifier = (match.group(1) or match.group(2)) if match else None
        if not specifier:
            return None
        if specifier.startswith("."):
            parts = [part for part in specifier.split("/") if part not in (".", "..")]
            return parts[0] if parts and parts[0] in top_dirs else source_module
        return specifier.split("/", 1)[0] if "/" in specifier and specifier.split("/", 1)[0] in top_dirs else None

    def run(self, task: Task) -> StrategyResult:
        top_dirs = {path.split("/", 1)[0] for path in self.source_files() if "/" in path}
        texts = self.read_all()  # 裸扫描不知道哪个文件相关，只能全读
        suffix = ".py" if any(path.endswith(".py") for path in texts) else ".ts"
        edges: set[tuple[str, str]] = set()
        evidence: dict[tuple[str, str], list[tuple[str, int, str]]] = {}
        for relative, text in texts.items():
            source_module = relative.split("/", 1)[0]
            for line, statement in self.imports_of(text, suffix):
                target = self.module_of_import(statement, suffix, source_module, top_dirs)
                if target and target != source_module:
                    edges.add((source_module, target))
                    evidence.setdefault((source_module, target), []).append((relative, line, statement))

        modules = sorted(top_dirs)
        answer: Any
        if task.id == "modules":
            answer = modules
        elif task.id == "edges":
            module = task.expected["module"]
            answer = {
                "outgoing": [(module, t) for s, t in sorted(edges) if s == module],
                "incoming": [(s, module) for s, t in sorted(edges) if t == module],
            }
        elif task.id == "evidence":
            edge = tuple(task.expected["edge"])
            answer = [{"file": f, "line": line, "statement": s} for f, line, s in evidence.get(edge, [])]
        elif task.id == "impact":
            answer = sorted({s for s, t in edges if t == "shared"})
        elif task.id == "undeclared":
            # 裸扫描没有模型，只能把全部边都列出来；它无法区分「已声明」与「未声明」
            answer = [{"source": s, "target": t, "file": f, "line": line, "statement": s_} for (s, t), items in sorted(evidence.items()) for f, line, s_ in items]
        elif task.id == "missing":
            answer = []  # 没有模型，裸扫描根本不知道「模型声明了什么」，无从检出 missing_in_code
        else:
            answer = None
        correct, note = task.check(answer)
        return StrategyResult(task.id, task.fixture.name, answer, correct, note, self.metrics.files_read, self.metrics.chars_read, 0)


# ---- B 组：Atlas 查询 ----


class AtlasQueries:
    """通过 MCP 协议层调用三个只读工具；不读源码文件。"""

    def __init__(self, repo: Path, model: Path) -> None:
        self.repo = repo
        self.model = model
        self.metrics = Metrics()

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        arguments = {"repo": str(self.repo), "model": str(self.model), **arguments}
        responses = handle_message({"jsonrpc": "2.0", "id": self.metrics.calls + 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        self.metrics.calls += 1
        (response,) = responses
        if "error" in response:
            raise RuntimeError(response["error"])
        result = response["result"]
        self.metrics.chars_read += len(json.dumps(result["structuredContent"], ensure_ascii=False))
        if result.get("isError"):
            raise RuntimeError(result["structuredContent"])
        return result["structuredContent"]

    def run(self, task: Task) -> StrategyResult:
        answer: Any
        if task.id == "modules":
            answer = self.call("get_architecture_overview", {})["modules"]
        elif task.id == "edges":
            module = task.expected["module"]
            context = self.call("get_module_context", {"module": module})
            answer = {
                "outgoing": [(e["source"], e["target"]) for e in context["outgoing"]],
                "incoming": [(e["source"], e["target"]) for e in context["incoming"]],
            }
        elif task.id == "evidence":
            edge = tuple(task.expected["edge"])
            context = self.call("get_module_context", {"module": edge[0]})
            answer = [
                {"file": item["file"], "line": item["line"], "statement": item["statement"]}
                for e in context["outgoing"]
                if (e["source"], e["target"]) == edge
                for item in e["observed"]
            ]
        elif task.id == "impact":
            context = self.call("get_module_context", {"module": "shared"})
            answer = sorted({e["source"] for e in context["incoming"]})
        elif task.id == "undeclared":
            report = self.call("check_drift", {})
            answer = [
                {"source": e["source"], "target": e["target"], "file": item["file"], "line": item["line"], "statement": item["statement"]}
                for e in report["undeclared_dependency"]
                for item in e["observed"]
            ]
        elif task.id == "missing":
            report = self.call("check_drift", {})
            answer = [{"source": e["source"], "target": e["target"]} for e in report["missing_in_code"]]
        else:
            answer = None
        correct, note = task.check(answer)
        return StrategyResult(task.id, task.fixture.name, answer, correct, note, 0, self.metrics.chars_read, self.metrics.calls)
