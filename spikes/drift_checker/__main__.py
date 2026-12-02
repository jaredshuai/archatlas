"""``python -m spikes.drift_checker`` 入口；退出码见 cli.EXIT_*。"""
from .cli import main

raise SystemExit(main())
