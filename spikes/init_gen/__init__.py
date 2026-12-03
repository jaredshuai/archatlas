"""向后兼容层：实现已迁入 ``archatlas.init_gen``，此处 re-export。"""
from archatlas.init_gen import *  # noqa: F401,F403
from archatlas.init_gen import __all__  # noqa: F401
