"""变更集与对账范围：从 git 或命令行取得变更文件，并判定全量还是增量。

增量模式只重算变更文件所在模块的出边。它与全量保持一致的前提是「其他模块的解析结果没有变」，
而一个模块的出边只会因自己文件的内容而变，除非：

1. 模型文件变了：declared 一侧整体失效（或模型在 ``--repo`` 之外，无法从 git 变更集跟踪）；
2. 模块清单翻了：某个一级目录从没有源码变成有源码（或反过来），或者 Python
   命名空间包（无顶层 ``__init__.py``）增删了 ``.py`` 文件、顶层 ``__init__.py``
   发生增删，其他模块里指向它的 import 会从「外部包」变成「内部依赖」，或反之。

遇到这些情况就退回全量，并把原因写进报告。
"""
from __future__ import annotations

import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from .observed import NON_BUSINESS_DIRS, is_source
from .report import Scope

MODEL_CHANGED = "model changed"
MODEL_OUTSIDE_REPO = "model is outside --repo, so its changes cannot be tracked"
INVENTORY_CHANGED = "module inventory changed"


class ChangeSetError(Exception):
    """取不到变更文件，或变更范围无法判定。"""


@dataclass(frozen=True)
class ChangedFile:
    path: str  # 相对 repo，正斜杠
    status: str  # M 修改、A 新增、D 删除、? 未知（未跟踪文件），未知按新增处理


def changed_since(repo: Path, ref: str) -> list[ChangedFile]:
    """工作区相对 git 引用的变更：已跟踪文件取 ``git diff``，再加上未跟踪的新文件。

    ``git diff`` 看不到从未 add 过的文件，而一个新文件里的越界 import 恰恰最需要抓到，
    所以未跟踪文件也算变更（遵守 ``.gitignore``）。重命名按「删除 + 新增」列出，两头都要重算。
    """
    if ref.startswith("-"):
        raise ChangeSetError(f"--changed-since 不能以 '-' 开头：{ref}")
    output = _git(repo, "diff", "--name-status", "--no-renames", "-z", "--relative", ref)
    fields = output.split("\0")
    changed = [ChangedFile(path, status[0]) for status, path in zip(fields[::2], fields[1::2]) if status]
    untracked = _git(repo, "ls-files", "--others", "--exclude-standard", "-z")
    changed.extend(ChangedFile(path, "?") for path in untracked.split("\0") if path)
    return sorted(changed, key=lambda item: item.path)


def changed_from_args(repo: Path, files: Sequence[str]) -> list[ChangedFile]:
    """把命令行传入的路径当作变更集：仍存在的按修改处理，已不存在的按删除处理。"""
    root = repo.resolve()
    changed: list[ChangedFile] = []
    for raw in files:
        path = Path(raw)
        resolved = (path if path.is_absolute() else Path.cwd() / path).resolve()
        if not resolved.is_relative_to(root):
            raise ChangeSetError(f"--changed-files 的路径不在 --repo 之内：{raw}")
        if resolved.is_dir():
            raise ChangeSetError(f"--changed-files 需要文件路径，而不是目录：{raw}")
        relative = resolved.relative_to(root).as_posix()
        if not resolved.exists():
            status = "D"
        else:
            tracked = subprocess.run(
                ["git", "-C", str(root), "ls-files", "--error-unmatch", "--", relative],
                capture_output=True,
                check=False,
            ).returncode == 0
            status = "M" if tracked else "?"
        changed.append(ChangedFile(relative, status))
    return sorted(changed, key=lambda item: item.path)


def plan_scope(
    changed: Sequence[ChangedFile],
    model: Path,
    repo: Path,
    inventory: Mapping[str, int],
    declared_modules: Sequence[str],
) -> Scope:
    """根据变更集决定对账范围。``inventory`` 是当前各一级目录的源码文件数（根目录散文件计入 ""）。"""
    root, model = repo.resolve(), model.resolve()
    paths = tuple(sorted({item.path for item in changed}))
    reasons: set[str] = set()
    affected: set[str] = set()
    added: dict[str, int] = {}
    if not model.is_relative_to(root):
        reasons.add(MODEL_OUTSIDE_REPO)
    for item in changed:
        if root / item.path == model:
            reasons.add(MODEL_CHANGED)
        if not is_source(item.path):
            continue  # 文档、配置等非源码文件不会改变任何模块的出边
        parts = item.path.split("/")
        top = parts[0] if len(parts) > 1 else ""
        if top in NON_BUSINESS_DIRS:
            continue  # 非业务/测试目录不参与任何模块的出边
        if top:
            affected.add(top)  # 新增的文件要算出它的出边；删除的文件可能带走出边
        if item.status == "M":
            continue
        if top and item.path.endswith(".py") and (
            item.path == f"{top}/__init__.py" or not (root / top / "__init__.py").is_file()
        ):
            reasons.add(INVENTORY_CHANGED)
        if item.status == "D":
            # 根目录下的散文件每个都是一个模块名；一级目录则是源码被删光才算翻转
            if not top or inventory.get(top, 0) == 0:
                reasons.add(INVENTORY_CHANGED)
        else:
            added[top] = added.get(top, 0) + 1
    for top, count in added.items():
        if not top or inventory.get(top, 0) <= count:
            reasons.add(INVENTORY_CHANGED)  # 这个目录里现在只有新增的文件：它此前没有源码
    if reasons:
        return Scope("full", tuple(declared_modules), (), paths, "; ".join(sorted(reasons)))
    skipped = tuple(module for module in declared_modules if module not in affected)
    return Scope("incremental", tuple(sorted(affected)), skipped, paths, None)


def _git(repo: Path, *args: str) -> str:
    process = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, encoding="utf-8", errors="replace", check=False
    )
    if process.returncode != 0:
        detail = process.stderr.strip() or f"exit code {process.returncode}"
        raise ChangeSetError(f"git {' '.join(args)} 失败：{detail}")
    return process.stdout
