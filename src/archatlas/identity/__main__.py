"""``python -m archatlas.identity`` 入口；统一命令为 ``uv run archatlas migrate``。"""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
