"""``python -m archatlas.init_gen`` 兼容入口；统一 CLI 请使用 ``archatlas init``。"""
from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
