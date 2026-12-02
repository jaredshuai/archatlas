"""从 observed import 事实生成 candidate LikeC4 草稿，需人工确认。"""

from .generator import Draft, EdgeCandidate, ModuleCandidate, render_c4, scan

__all__ = ["Draft", "EdgeCandidate", "ModuleCandidate", "render_c4", "scan"]
