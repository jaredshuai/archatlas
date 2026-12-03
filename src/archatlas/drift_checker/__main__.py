"""``python -m archatlas.drift_checker`` 入口；统一命令为 ``uv run archatlas check``。"""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
