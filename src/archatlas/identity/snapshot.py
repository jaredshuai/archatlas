"""从 git 提交树直接读取模块快照：文件集合、顶层符号、对外依赖。

不检出工作区：用 ``git ls-tree -r`` 列文件、``git show <commit>:<path>`` 读内容，
因此 ``--base`` / ``--head`` 可以是任意两个 ref，工作区处于什么状态都不影响结论。
这是 ``observed`` 层的确定性事实提取：只读 git 对象，不执行任何代码。
"""
from __future__ import annotations

import ast
import subprocess
from collections.abc import Iterator
from pathlib import Path

from .model import ModuleSnapshot

# 与 drift_checker 保持一致：只看这些后缀，跳过工具目录
SOURCE_SUFFIXES = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".java")
SKIP_DIRS = frozenset({"__pycache__", ".venv", "venv", "node_modules", ".git", "dist", "build", "target"})

# TS / Java 的顶层类型与函数声明：词法级识别，不是解析器
_TS_DECL = frozenset({"class", "interface", "function", "enum", "type"})
_JAVA_DECL = frozenset({"class", "interface", "enum", "record"})


class GitError(Exception):
    """git 命令失败，或 ref 无法解析。"""


def git(repo: Path, *args: str) -> str:
    process = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8", errors="replace", check=False
    )
    if process.returncode != 0:
        raise GitError(f"git {' '.join(args)} 失败：{process.stderr.strip() or process.returncode}")
    return process.stdout


def resolve_commit(repo: Path, ref: str) -> str:
    """把 ref 解析成短 SHA，同时验证它存在。"""
    return git(repo, "rev-parse", "--short", ref).strip()


def list_files(repo: Path, commit: str) -> list[str]:
    """提交树里的全部文件路径（正斜杠，已排序）。"""
    output = git(repo, "ls-tree", "-r", "--name-only", "-z", commit)
    return sorted(item for item in output.split("\0") if item)


def read_file(repo: Path, commit: str, path: str) -> str:
    return git(repo, "show", f"{commit}:{path}")


def module_names(files: list[str]) -> set[str]:
    """一级目录名；仓库根目录下的散文件不属于任何模块。"""
    return {path.split("/", 1)[0] for path in files if "/" in path}


def snapshot_modules(repo: Path, commit: str, files: list[str] | None = None) -> dict[str, ModuleSnapshot]:
    """按一级目录切分文件，逐模块产出快照。"""
    files = list_files(repo, commit) if files is None else files
    by_module: dict[str, list[str]] = {}
    for path in files:
        parts = path.split("/", 1)
        if len(parts) == 1 or any(part in SKIP_DIRS for part in path.split("/")):
            continue
        by_module.setdefault(parts[0], []).append(path)

    snapshots: dict[str, ModuleSnapshot] = {}
    for module, paths in sorted(by_module.items()):
        sources = [path for path in paths if path.endswith(SOURCE_SUFFIXES)]
        symbols: set[str] = set()
        dependencies: set[str] = set()
        for path in sources:
            text = read_file(repo, commit, path)
            symbols.update(extract_symbols(path, text))
            dependencies.update(target for target in extract_import_targets(path, text) if target != module)
        snapshots[module] = ModuleSnapshot(
            name=module,
            commit=commit,
            files=frozenset(path.split("/", 1)[1] for path in paths),
            symbols=frozenset(symbols),
            dependencies=frozenset(dependencies),
        )
    return snapshots


def rename_pairs(repo: Path, base: str, head: str) -> list[tuple[str, str]]:
    """``git diff -M --name-status`` 判定为 R 的 (旧路径, 新路径) 列表。

    这是辅助信号：Git 用内容相似度猜测重命名，阈值可调，函数级移动或大改会漏掉。
    它只能作为证据之一，不能单独决定身份（GLOSSARY：身份不等于 Git 的 rename 检测结果）。
    """
    output = git(repo, "diff", "-M", "--name-status", "-z", base, head)
    fields = output.split("\0")
    pairs: list[tuple[str, str]] = []
    index = 0
    while index < len(fields):
        status = fields[index]
        if not status:
            index += 1
            continue
        if status.startswith("R"):
            # R100\0old\0new
            pairs.append((fields[index + 1], fields[index + 2]))
            index += 3
        elif status.startswith("C"):
            index += 3  # 复制：不是身份迁移，跳过
        else:
            index += 2
    return pairs


# ---- 符号与依赖 ----


def extract_symbols(path: str, text: str) -> set[str]:
    """顶层定义名。Python 用 ast；TS / Java 用词法正则，只认带名字的声明。"""
    if path.endswith(".py"):
        return _python_symbols(text)
    if path.endswith(".java"):
        return _lexical_symbols(text, _JAVA_DECL)
    return _lexical_symbols(text, _TS_DECL)


def _python_symbols(text: str) -> set[str]:
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    return {node.name for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))}


def _lexical_symbols(text: str, keywords: frozenset[str]) -> set[str]:
    import re

    pattern = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?(" + "|".join(sorted(keywords)) + r")\s+([A-Za-z_$][\w$]*)", re.MULTILINE)
    return {match.group(2) for match in pattern.finditer(text)}


def extract_import_targets(path: str, text: str) -> set[str]:
    """import 到的内部目标首段（一级模块名）；标准库与三方包因首段不是模块名而被后续过滤。"""
    import re

    if path.endswith(".py"):
        targets: set[str] = set()
        for match in re.finditer(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", text, re.MULTILINE):
            raw = match.group(1) or match.group(2)
            if raw and not raw.startswith("."):
                targets.add(raw.split(".")[0])
        return targets
    if path.endswith(".java"):
        return {match.group(1).split(".")[0] for match in re.finditer(r"^\s*import\s+(?:static\s+)?([\w.]+)", text, re.MULTILINE)}
    # TS / JS：相对路径按 ../<module>/ 解析；裸说明符取首段
    targets = set()
    for match in re.finditer(r"""(?:import|export)\s[^'"]*?from\s+['"]([^'"]+)['"]|import\s*\(\s*['"]([^'"]+)['"]""", text):
        specifier = match.group(1) or match.group(2)
        if not specifier:
            continue
        if specifier.startswith("."):
            parts = specifier.split("/")
            # 从 ../ 开始逐级上跳，跳到模块根之后的下一段就是目标模块
            depth = 0
            for part in parts:
                if part == "..":
                    depth += 1
                else:
                    break
            rest = [part for part in parts if part not in (".", "..")]
            if depth >= 1 and rest:
                targets.add(rest[0])
        elif "/" in specifier:
            targets.add(specifier.split("/", 1)[0])
    return targets


def iter_source_files(files: list[str]) -> Iterator[str]:
    for path in files:
        if path.endswith(SOURCE_SUFFIXES) and not any(part in SKIP_DIRS for part in path.split("/")[:-1]):
            yield path
