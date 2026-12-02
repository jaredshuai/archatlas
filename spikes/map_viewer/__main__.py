"""`python -m spikes.map_viewer` 兼容入口；等价于 `archatlas map`。"""
from archatlas.map_viewer.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
