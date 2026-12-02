"""observed 层：用标准库 ast 静态提取源码中真实存在的跨模块 import。

- 模块 = ``--repo`` 下的一级目录，例如 ``orders/service.py`` 属于 ``orders``；
- import 的双方属于不同一级目录，才算一条跨模块依赖；模块内部互调不记录；
- 每条依赖都带 ``file:line`` 证据，指向 import 语句所在行。

这是确定性的静态事实层：只读源码文本，不导入、不执行被扫描的代码。
"""
from __future__ import annotations

import ast
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

# 扫描时跳过的目录：不是源码，或由工具生成
SKIP_DIRS = frozenset(
    {"__pycache__", ".venv", "venv", "node_modules", ".git", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
)


@dataclass(frozen=True, order=True)
class ImportEvidence:
    """一条 observed 依赖的代码证据。"""

    file: str  # 相对 repo 根目录的路径，统一用正斜杠
    line: int  # import 语句所在行（1-based）
    statement: str  # ast.unparse 还原的 import 语句
    imported: str  # 解析到的内部模块点分名，如 payments.gateway


@dataclass(frozen=True)
class ObservedGraph:
    """observed 跨模块依赖：键为 (来源模块, 目标模块)，值为全部代码证据。"""

    edges: dict[tuple[str, str], tuple[ImportEvidence, ...]]


def iter_python_files(repo: Path) -> Iterator[Path]:
    """按路径顺序列出 repo 下全部 .py 文件，跳过工具目录与隐藏目录。"""
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS and not name.startswith("."))
        for filename in sorted(filenames):
            if filename.endswith(".py"):
                yield Path(dirpath) / filename


def extract_observed(repo: Path) -> ObservedGraph:
    """扫描 repo 下全部 .py 文件，返回跨模块 import 边（键与证据均已排序）。"""
    if not repo.is_dir():
        raise NotADirectoryError(f"--repo 不是目录：{repo}")
    files = list(iter_python_files(repo))
    # 源码里实际存在的全部内部模块；标准库与第三方包不在其中，因此不会被当成依赖
    known = {_dotted_name(path.relative_to(repo)) for path in files}
    known.discard("")

    edges: dict[tuple[str, str], set[ImportEvidence]] = {}
    for path in files:
        relative = path.relative_to(repo)
        if len(relative.parts) == 1:
            continue  # 仓库根目录下的散文件不属于任何模块，不作为依赖的来源
        source_module = relative.parts[0]
        tree = ast.parse(path.read_bytes(), filename=str(path))
        for node in ast.walk(tree):
            for imported in _imported_modules(node, _package_name(relative), known):
                target_module = imported.split(".", 1)[0]
                if target_module != source_module:
                    evidence = ImportEvidence(relative.as_posix(), node.lineno, ast.unparse(node), imported)
                    edges.setdefault((source_module, target_module), set()).add(evidence)
    return ObservedGraph({key: tuple(sorted(values)) for key, values in sorted(edges.items())})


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
    """若 node 是 import 语句，产出它实际引入的内部模块点分名。"""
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
