"""统一 CLI：``uv run archatlas <cmd>``。

子命令与既有入口一一对应，退出码口径不变：

- ``check``     对账模型与源码（= ``python -m spikes.drift_checker``）：0 无漂移 / 2 有漂移 / 1 出错
- ``map``       生成离线 2D 活地图（= ``python -m spikes.map_viewer``）
- ``migrate``   推导重构身份迁移提案（= ``python -m spikes.identity``）
- ``mcp``       启动只读 stdio MCP Server（= ``python -m spikes.atlas_mcp``）
- ``benchmark`` Agent A/B 对照评测（= ``python -m spikes.benchmark``）

各子命令直接复用既有实现，不复制逻辑；``spikes.*`` 保留为向后兼容层。
"""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from archatlas import __version__

EXIT_OK = 0
EXIT_ERROR = 1


class _ArgumentParser(argparse.ArgumentParser):
    """参数错误时用 1 退出；argparse 默认的 2 在本仓约定里表示「发现漂移」。"""

    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="archatlas", description="ArchAtlas：声明式活地图 + 确定性漂移核验。")
    parser.add_argument("--version", action="version", version=f"archatlas {__version__}")
    subcommands = parser.add_subparsers(dest="command", metavar="<command>")

    check = subcommands.add_parser("check", help="对账 LikeC4 模型与源码：0 无漂移 / 2 有漂移 / 1 出错")
    check.add_argument("--repo", required=True, help="源码根目录；一级目录即模块")
    check.add_argument("--model", required=True, help="LikeC4 模型文件（.c4）")
    check.add_argument("--format", choices=("markdown", "json"), default="markdown", help="输出格式，默认 markdown")
    changes = check.add_mutually_exclusive_group()
    changes.add_argument("--changed-since", help="只核验相对此 git 引用有变更的文件所在模块")
    changes.add_argument("--changed-files", nargs="+", metavar="FILE", help="只核验这些变更文件所在模块")

    init = subcommands.add_parser("init", help="从源码 import 事实生成 candidate LikeC4 草稿（需人工确认）")
    init.add_argument("--repo", required=True, help="源码根目录；一级目录即候选模块")
    init.add_argument("--out", required=True, help="输出的 .c4 路径；默认不覆盖已有文件")
    init.add_argument("--report", help="可选：输出伴随的 candidate.json 候选清单")
    init.add_argument("--force", action="store_true", help="允许覆盖已存在的 --out 文件")
    init.add_argument("--app-name", default="application", help="LikeC4 中 application 元素的名称")
    init.add_argument("--layered", action="store_true", help="生成三层控密 .c4，并写出 guide-manifest.json")
    init.add_argument("--guide", help="guide-manifest.json 路径；只能与 --layered 同用，默认为 --out 同目录")

    guide_check = subcommands.add_parser(
        "guide-check",
        help="核对业务流转/状态机契约与模型是否还指得到彼此：0 引用都在 / 2 有引用缺失 / 1 出错",
    )
    guide_check.add_argument("--model", required=True, help="LikeC4 模型文件（.c4）")
    guide_check.add_argument("--guide", help="guide-manifest.json 路径；默认取 --model 同目录")
    guide_check.add_argument("--format", choices=("markdown", "json"), default="markdown", help="输出格式，默认 markdown")

    map_ = subcommands.add_parser("map", help="生成离线单文件 2D 交互活地图")
    map_.add_argument("--repo", required=True, help="源码根目录")
    map_.add_argument("--model", required=True, help="LikeC4 模型文件（.c4）")
    map_.add_argument("--out", required=True, help="输出 HTML 路径")
    map_.add_argument(
        "--renderer",
        choices=("auto", "likec4", "legacy", "guide"),
        default="legacy",
        help=(
            "legacy = 零 Node 轻量离线 HTML；"
            "likec4 = 官方原生单文件 HTML；"
            "guide = 官方 ReactLikeC4 + 左图右旁白薄导览壳单文件 HTML；"
            "auto 在缺少 CLI 时回退 legacy"
        ),
    )

    migrate = subcommands.add_parser("migrate", help="对比两个 git 提交，推导重构身份迁移提案")
    migrate.add_argument("--repo", required=True, help="git 仓库路径")
    migrate.add_argument("--base", required=True, help="基线 ref")
    migrate.add_argument("--head", required=True, help="对比 ref")
    migrate.add_argument("--format", choices=("markdown", "json"), default="markdown", help="输出格式，默认 markdown")

    subcommands.add_parser("mcp", help="启动只读 stdio MCP Server（JSON-RPC 2.0）")

    benchmark = subcommands.add_parser("benchmark", help="运行 Agent A/B 对照评测基准")
    benchmark.add_argument("--format", choices=("markdown", "json"), default="markdown", help="输出格式，默认 markdown")
    benchmark.add_argument("--scratch", help="任务 5 / 6 的临时副本目录；默认用系统临时目录")
    benchmark.add_argument("--fixtures", help="公开夹具目录；安装 wheel 后必须显式提供")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return EXIT_ERROR
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

    if args.command == "check":
        from archatlas.drift_checker.cli import main as check_main

        argv_ = ["--repo", args.repo, "--model", args.model, "--format", args.format]
        if args.changed_since is not None:
            argv_ += ["--changed-since", args.changed_since]
        if args.changed_files:
            argv_ += ["--changed-files", *args.changed_files]
        return check_main(argv_)
    if args.command == "init":
        from archatlas.init_gen.cli import main as init_main

        argv_ = ["--repo", args.repo, "--out", args.out]
        if args.report:
            argv_ += ["--report", args.report]
        if args.force:
            argv_.append("--force")
        if args.app_name:
            argv_ += ["--app-name", args.app_name]
        if args.layered:
            argv_.append("--layered")
        if args.guide:
            argv_ += ["--guide", args.guide]
        return init_main(argv_)
    if args.command == "guide-check":
        from archatlas.guide.check import main as guide_check_main

        argv_ = ["--model", args.model, "--format", args.format]
        if args.guide:
            argv_ += ["--guide", args.guide]
        return guide_check_main(argv_)
    if args.command == "map":
        from archatlas.map_viewer.cli import main as map_main

        return map_main(
            ["--repo", args.repo, "--model", args.model, "--out", args.out, "--renderer", args.renderer]
        )
    if args.command == "migrate":
        from archatlas.identity.cli import main as migrate_main

        return migrate_main(["--repo", args.repo, "--base", args.base, "--head", args.head, "--format", args.format])
    if args.command == "mcp":
        from archatlas.atlas_mcp.__main__ import main as mcp_main

        return mcp_main()
    if args.command == "benchmark":
        from archatlas.benchmark.__main__ import main as benchmark_main

        argv_ = ["--format", args.format]
        if args.scratch:
            argv_ += ["--scratch", args.scratch]
        if args.fixtures:
            argv_ += ["--fixtures", args.fixtures]
        return benchmark_main(argv_)
    parser.error(f"未知命令：{args.command}")
    return EXIT_ERROR  # pragma: no cover


if __name__ == "__main__":
    raise SystemExit(main())
