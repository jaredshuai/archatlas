"""``spikes.*`` 向后兼容层：实现已迁入 ``archatlas.*``，这里只做 re-export。

保留它是为了让既有的 ``from spikes.drift_checker import ...`` 与 ``python -m spikes.drift_checker``
继续可用；新代码请直接使用 ``archatlas.*`` 或统一 CLI ``uv run archatlas <cmd>``。
"""
