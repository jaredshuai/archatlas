"""observed 层：静态提取源码中真实存在的跨模块依赖。

- Python 用标准库 ``ast``；TS/JS 与 Java 用词法级扫描（见 js_imports.py / java_imports.py）；
- 模块 = ``--repo`` 下的一级目录，例如 ``orders/service.py`` 属于 ``orders``；
- 依赖的双方属于**不同**一级目录，才算一条跨模块依赖；模块内部互调不记录；
- 每条依赖都带 ``file:line`` 证据，指向 import 语句所在行。

这是确定性的静态事实层：只读源码文本，不导入、不执行被扫描的代码。
"""
from __future__ import annotations

import ast
import os
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from pathlib import Path

from .java_imports import (
    JAVA_SOURCE_SUFFIXES,
    extract_java_dependencies,
    infer_java_package_prefixes,
)
from .js_imports import (
    JS_SOURCE_SUFFIXES,
    SourceError,
    extract_js_imports,
    resolve_js_specifier,
)

SOURCE_SUFFIXES = (".py",) + JS_SOURCE_SUFFIXES + JAVA_SOURCE_SUFFIXES

# 扫描时跳过的目录：不是源码，或由工具生成（任意层级）
SKIP_DIRS = frozenset(
    {"__pycache__", ".venv", "venv", "node_modules", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
)

# 一级目录中的非业务/测试目录：observed 与 init 共用同一口径，避免「init 无漂移、check 报测试目录」。
NON_BUSINESS_DIRS = frozenset(
    {
        "arch", "tests", "test", "__tests__", "docs", "doc", "examples", "scripts", "tools",
        "build", "dist", "target", "out", "bin", "obj", ".git", ".github", ".venv", "venv",
        "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea", ".vscode",
    }
)


def is_business_path(relative: tuple[str, ...]) -> bool:
    """相对路径是否属于业务源码：源码根下的散文件与一级非业务目录都不算。"""
    return len(relative) > 1 and relative[0] not in NON_BUSINESS_DIRS


@dataclass(frozen=True, order=True)
class ImportEvidence:
    """一条 observed 依赖的代码证据。"""

    file: str  # 相对 repo 根目录的路径，统一用正斜杠
    line: int  # import 语句所在行（1-based）
    statement: str  # Python 为 ast.unparse 的还原文本；TS/JS 与 Java 为原文切片（连续空白折叠）
    imported: str  # 解析到的内部模块：Python/Java 为点分名（payments.gateway），TS/JS 为仓库内路径（payments/gateway）


@dataclass(frozen=True)
class ObservedGraph:
    """observed 跨模块依赖：键为 (来源模块, 目标模块)，值为全部代码证据。"""

    edges: dict[tuple[str, str], tuple[ImportEvidence, ...]]


def is_source(path: str) -> bool:
    return path.endswith(SOURCE_SUFFIXES)


def list_source_files(repo: Path) -> list[Path]:
    """按路径排序列出 repo 下全部受支持的源码文件，跳过工具目录与隐藏目录。"""
    if not repo.is_dir():
        raise NotADirectoryError(f"--repo 不是目录：{repo}")
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS and not name.startswith("."))
        files.extend(Path(dirpath) / name for name in filenames if is_source(name))
    return sorted(files)


def source_inventory(files: Collection[Path], repo: Path) -> dict[str, int]:
    """各一级目录下现有的源码文件数；仓库根目录下的散文件计入 ""。"""
    inventory: dict[str, int] = {}
    for path in files:
        parts = path.relative_to(repo).parts
        top = parts[0] if len(parts) > 1 else ""
        if top in NON_BUSINESS_DIRS:
            continue
        inventory[top] = inventory.get(top, 0) + 1
    return inventory


def extract_observed(
    repo: Path,
    source_modules: Collection[str] | None = None,
    files: list[Path] | None = None,
) -> ObservedGraph:
    """提取跨模块依赖边（键与证据均已排序）。

    ``source_modules`` 为 None 时扫描全部源码；否则只扫描这些一级目录下的文件（增量模式）。
    解析要用的模块清单（Python 的已知模块名、TS/JS 的一级目录）始终按全量文件列表计算。
    """
    files = list_source_files(repo) if files is None else list(files)
    relatives = {path: path.relative_to(repo) for path in files}
    business = [path for path in files if is_business_path(relatives[path].parts)]
    top_dirs = {relatives[path].parts[0] for path in business}
    known = {_dotted_name(relatives[path]) for path in business if path.suffix == ".py"}
    known.discard("")
    java_prefixes = infer_java_package_prefixes(business, repo)

    edges: dict[tuple[str, str], set[ImportEvidence]] = {}
    for path in business:
        relative = relatives[path]
        source_module = relative.parts[0]
        if source_modules is not None and source_module not in source_modules:
            continue
        if path.suffix == ".py":
            dependencies = _python_dependencies(path, _package_name(relative), known)
        elif path.suffix == ".java":
            dependencies = _java_dependencies(path, relative.as_posix(), top_dirs, java_prefixes)
        else:
            dependencies = _js_dependencies(path, relative.as_posix(), top_dirs)
        for line, statement, imported in dependencies:
            if path.suffix in JS_SOURCE_SUFFIXES:
                target_module = imported.split("/", 1)[0]
            else:
                target_module = imported.split(".", 1)[0]
            if target_module != source_module:
                evidence = ImportEvidence(relative.as_posix(), line, statement, imported)
                edges.setdefault((source_module, target_module), set()).add(evidence)
    return ObservedGraph({key: tuple(sorted(values)) for key, values in sorted(edges.items())})


# ---- Python ----


def _python_dependencies(path: Path, package: str, known: set[str]) -> Iterator[tuple[int, str, str]]:
    """产出 (行号, 还原的 import 语句, 内部模块点分名)。"""
    tree = ast.parse(path.read_bytes(), filename=str(path))
    for node in ast.walk(tree):
        for imported in _imported_modules(node, package, known):
            yield node.lineno, ast.unparse(node), imported


def _dotted_name(relative: Path) -> str:
    """文件路径 → 模块点分名：orders/service.py → orders.service，orders/__init__.py → orders。"""
    parts = list(relative.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _package_name(relative: Path) -> str:
    """文件所属的包，即相对导入的起点；包自己的 __init__.py 以包名为准。"""
    module = _dotted_name(relative)
    return module if relative.name == "__init__.py" else module.rpartition(".")[0]


def _imported_modules(node: ast.AST, package: str, known: set[str]) -> Iterator[str]:
    """若 node 是 import 语句，产出它实际引入的内部模块点分名。

    被导入的模块名在源码树里找不到任何已知前缀时，视为标准库或第三方包，不产出。
    """
    if isinstance(node, ast.Import):
        for alias in node.names:
            resolved = _longest_known_prefix(alias.name, known)
            if resolved:
                yield resolved
    elif isinstance(node, ast.ImportFrom):
        base = _relative_base(node, package) if node.level else node.module
        if base is None:
            return  # 超出顶层包的相对导入：源码本身无法运行，忽略
        for alias in node.names:
            # from a.b import c 优先按子模块 a.b.c 解析；c 只是符号时回落到 a.b
            submodule = f"{base}.{alias.name}" if base and alias.name != "*" else ""
            if submodule and submodule in known:
                yield submodule
                continue
            resolved = _longest_known_prefix(base, known)
            if resolved:
                yield resolved


def _longest_known_prefix(dotted: str, known: set[str]) -> str | None:
    """返回 dotted 最长的、确实存在于源码的前缀；完全未知时返回 None。"""
    parts = dotted.split(".")
    for size in range(len(parts), 0, -1):
        prefix = ".".join(parts[:size])
        if prefix in known:
            return prefix
    return None


def _relative_base(node: ast.ImportFrom, package: str) -> str | None:
    """把 ``from ..x import y`` 的相对基准解析成绝对包名。"""
    parts = package.split(".") if package else []
    keep = len(parts) - (node.level - 1)
    return ".".join(parts[:keep]) if keep >= 0 else None


# ---- TS / JS ----


def _js_dependencies(path: Path, importer: str, top_dirs: Collection[str]) -> Iterator[tuple[int, str, str]]:
    """产出 (行号, 语句原文切片, 仓库内规范化路径)。"""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SourceError(f"{importer}: 不是合法的 UTF-8 文本") from exc
    for statement in extract_js_imports(text, importer):
        target = resolve_js_specifier(statement.specifier, importer, top_dirs)
        if target is not None:
            yield statement.line, statement.statement, target


# ---- Java ----


def _java_dependencies(
    path: Path,
    importer: str,
    top_dirs: Collection[str],
    package_prefixes: Collection[str],
) -> Iterator[tuple[int, str, str]]:
    """产出 (行号, 语句原文切片, 一级模块名)：import 与内联全限定名引用。"""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise SourceError(f"{importer}: 不是合法的 UTF-8 文本") from exc
    yield from extract_java_dependencies(text, top_dirs, package_prefixes, importer)
