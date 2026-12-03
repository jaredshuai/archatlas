"""`python -m spikes.identity` 兼容入口；等价于 `archatlas migrate`。"""
from archatlas.identity.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
