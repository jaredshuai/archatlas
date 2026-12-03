"""``python -m spikes.benchmark`` 兼容入口；等价于 ``archatlas benchmark``。"""
from archatlas.benchmark.__main__ import *  # noqa: F401,F403
from archatlas.benchmark.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
