"""`python -m spikes.drift_checker` 兼容入口；等价于 `archatlas check`。"""
from archatlas.drift_checker.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
