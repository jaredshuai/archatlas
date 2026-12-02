"""``python -m spikes.init_gen`` 兼容入口；等价于 ``archatlas init``。"""
from archatlas.init_gen.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
