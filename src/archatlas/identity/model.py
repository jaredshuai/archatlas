"""身份连续性与迁移提案的数据模型。

术语按 GLOSSARY.md：
- ``ModuleSnapshot`` 是 ``observed`` 层的确定性事实：某个 git 提交下一个一级目录的文件、符号与依赖；
- ``MigrationProposal`` 是 ``inferred`` 层的提案：由结构信号推导，带证据与相似度，
  ``status`` 恒为 ``requires_confirmation``，须由人确认后才可能影响 ``confirmed`` 身份。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal


@dataclass(frozen=True)
class Evidence:
    """一条支撑提案的 ``observed`` 证据。"""

    kind: str  # git_rename | file_path | symbol | dependency
    detail: str  # 人可读的说明
    source: str  # 证据所在位置（文件路径或 git 输出片段）


@dataclass(frozen=True)
class ModuleSnapshot:
    """一个一级目录（模块）在某次提交下的确定性快照。"""

    name: str
    commit: str  # 所属提交的短 SHA
    files: frozenset[str]  # 相对模块根目录的文件路径（不含模块名前缀）
    symbols: frozenset[str]  # 顶层定义名：Python 的 class / def，TS / Java 的 class / interface / function
    dependencies: frozenset[str]  # 对外依赖：import 到的其他一级模块名

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "commit": self.commit,
            "files": sorted(self.files),
            "symbols": sorted(self.symbols),
            "dependencies": sorted(self.dependencies),
        }


@dataclass(frozen=True)
class Similarity:
    """两个快照之间的结构相似度分解；每一项都是 0..1 的确定性数值。"""

    file_overlap: float  # 文件相对路径的 Jaccard 重叠
    symbol_overlap: float  # 顶层符号的 Jaccard 重叠
    git_rename_ratio: float  # git -M 判定为 R（重命名/移动）的文件占来源模块文件的比例
    shared_symbols: tuple[str, ...] = ()  # 两侧共有的符号（已排序，最多列前若干个）
    renamed_files: tuple[tuple[str, str], ...] = ()  # git 判定的 (旧路径, 新路径)

    @property
    def score(self) -> float:
        """综合相似度：文件路径 0.35 + 符号 0.45 + git 重命名 0.20。

        符号权重最高，因为文件改名不影响符号，而符号改名才是真正的语义变化；
        git 重命名只是辅助信号（GLOSSARY：身份不等于 Git 的 rename 检测结果）。
        """
        return round(0.35 * self.file_overlap + 0.45 * self.symbol_overlap + 0.20 * self.git_rename_ratio, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": self.score,
            "file_overlap": round(self.file_overlap, 4),
            "symbol_overlap": round(self.symbol_overlap, 4),
            "git_rename_ratio": round(self.git_rename_ratio, 4),
            "shared_symbols": list(self.shared_symbols),
            "renamed_files": [list(pair) for pair in self.renamed_files],
        }


@dataclass(frozen=True)
class MigrationProposal:
    """一条 ``inferred`` 迁移提案；永远 ``requires_confirmation``。"""

    kind: str  # rename | move | split | merge | ambiguous | new_candidate
    source_modules: tuple[str, ...]  # base 侧模块
    target_modules: tuple[str, ...]  # head 侧模块
    similarities: dict[tuple[str, str], Similarity]  # (source, target) → 相似度
    evidence: tuple[Evidence, ...]
    status: Literal["requires_confirmation"] = "requires_confirmation"
    reason: str = ""  # 推导依据的人可读说明

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "source_modules": list(self.source_modules),
            "target_modules": list(self.target_modules),
            "status": self.status,
            "reason": self.reason,
            "similarities": [
                {"source": source, "target": target, **similarity.to_dict()} for (source, target), similarity in sorted(self.similarities.items())
            ],
            "evidence": [{"kind": item.kind, "detail": item.detail, "source": item.source} for item in self.evidence],
        }
