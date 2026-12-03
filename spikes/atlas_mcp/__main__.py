"""`python -m spikes.atlas_mcp` 兼容入口；等价于 `archatlas mcp`。"""
from archatlas.atlas_mcp.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
