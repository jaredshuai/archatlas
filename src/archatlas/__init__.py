"""ArchAtlas：面向 AI 编程的、可递归展开的 2D 工程语义地图。

统一入口 ``uv run archatlas <cmd>``；``spikes.*`` 保留为向后兼容层。
术语按 GLOSSARY.md：``observed`` / ``declared`` / ``inferred`` / ``confirmed``。
"""

from importlib.metadata import version

__version__ = version("archatlas")
