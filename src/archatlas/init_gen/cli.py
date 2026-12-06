"""CLI 入口：``archatlas init --repo <dir> --out <model.c4> [--report <candidate.json>] [--force]``。"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from archatlas.drift_checker.model import load_declared
from archatlas.drift_checker.observed import extract_observed
from archatlas.drift_checker.report import reconcile
from archatlas.guide.layered import render_layered_c4
from archatlas.guide.manifest import AUTHORED_SECTIONS, build_guide_manifest
from archatlas.init_gen.generator import render_c4, scan

EXIT_OK = 0
EXIT_ERROR = 1


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(prog="archatlas init", description="从源码 import 事实生成 LikeC4 候选草稿（candidate，需人工确认）。")
    parser.add_argument("--repo", required=True, type=Path, help="源码根目录；一级业务目录 = 候选模块")
    parser.add_argument("--out", required=True, type=Path, help="输出的 .c4 路径；建议 <repo>/arch/model.c4，这样 link 相对路径才正确")
    parser.add_argument("--report", type=Path, help="可选：输出伴随的 candidate.json 候选清单")
    parser.add_argument("--force", action="store_true", help="允许覆盖已存在的 --out 文件（默认拒绝，防止覆盖人工已确认的图纸）")
    parser.add_argument(
        "--app-name",
        default="application",
        help="LikeC4 中 application 元素的名称；连字符会自动规范化为下划线（须为合法标识符）",
    )
    parser.add_argument("--layered", action="store_true", help="生成三层控密 .c4，并写出 guide-manifest.json")
    parser.add_argument("--guide", type=Path, help="guide-manifest.json 路径；只能与 --layered 同用，默认为 --out 同目录")
    return parser


def normalize_app_name(raw: str) -> str:
    """把仓库名习惯的连字符转成 LikeC4 合法标识符：``acme-billing`` → ``acme_billing``。"""
    return raw.replace("-", "_")


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    if not args.repo.is_dir():
        print(f"error: --repo 不是目录：{args.repo}", file=sys.stderr)
        return EXIT_ERROR
    if args.out.exists() and not args.force:
        print(
            f"error: --out 已存在：{args.out}；默认不覆盖，以免破坏人工已确认的图纸。确认要覆盖请加 --force",
            file=sys.stderr,
        )
        return EXIT_ERROR
    app_name = normalize_app_name(args.app_name)
    if not app_name or not app_name.replace("_", "a").isalnum() or app_name[0].isdigit():
        print(f"error: --app-name 必须是合法标识符：{args.app_name!r}", file=sys.stderr)
        return EXIT_ERROR
    guide_path: Path | None = None
    if args.guide is not None and not args.layered:
        print("error: --guide 只能与 --layered 一起使用", file=sys.stderr)
        return EXIT_ERROR
    if args.layered:
        guide_path = args.guide or (args.out.parent / "guide-manifest.json")
        if guide_path.exists() and not args.force:
            print(
                f"error: guide 已存在：{guide_path}；默认不覆盖。确认要覆盖请加 --force",
                file=sys.stderr,
            )
            return EXIT_ERROR
    try:
        draft = scan(args.repo)
        text = render_layered_c4(draft, app_name, args.out) if args.layered else render_c4(draft, app_name, args.out)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        if args.report is not None:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(draft.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
        verification = self_check(args.repo, args.out)
        if args.layered and not verification.startswith("PARSE_ERROR"):
            guide_status = _write_guide(args.repo, args.out, draft, app_name, text, guide_path)
            if guide_status != EXIT_OK:
                return guide_status
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    guide_note = f"  guide={guide_path.as_posix()}" if args.layered and guide_path is not None and guide_path.is_file() else ""
    print(
        f"written: {args.out.as_posix()}  modules={len(draft.modules)}  edges={len(draft.edges)}"
        f"  shared_foundations={len(draft.shared_foundations)}  islands={len(draft.islands)}"
        f"  self_check={verification}{guide_note}"
    )
    if draft.notes:
        print("needs_confirmation:", file=sys.stderr)
        for note in draft.notes:
            print(f"  - {note}", file=sys.stderr)
    if verification.startswith("PARSE_ERROR"):
        # 自检解析失败说明生成的模型不可用；不能静默 exit 0 让 CI / 脚本误以为成功
        print("error: init 自检失败，生成的模型无法被 drift_checker 解析", file=sys.stderr)
        return EXIT_ERROR
    return EXIT_OK


def _write_guide(
    repo: Path,
    model: Path,
    draft: object,
    app_name: str,
    text: str,
    guide_path: Path | None,
) -> int:
    """写出 guide-manifest.json。L1 超预算或谓词门禁失败时返回 1，不把不合格契约当成成功。"""
    if guide_path is None:
        print("error: 缺少 guide 输出路径", file=sys.stderr)
        return EXIT_ERROR
    from archatlas.init_gen.generator import Draft

    if not isinstance(draft, Draft):
        print("error: 内部分层草稿类型不正确", file=sys.stderr)
        return EXIT_ERROR
    try:
        declared = load_declared(model, repo)
        observed = extract_observed(repo)
        report = reconcile(repo.as_posix(), model.as_posix(), declared, observed)
        manifest = build_guide_manifest(
            draft, app_name, report, text, authored=read_authored_sections(guide_path)
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    lint = manifest["predicateLint"]
    if lint:
        print("error: 分层视图谓词门禁失败", file=sys.stderr)
        for item in lint:
            print(f"  - {item}", file=sys.stderr)
        return EXIT_ERROR
    failed = [view for view in manifest["views"] if view["layer"] == "module" and not view["nodeBudget"]["passed"]]
    if failed:
        print("error: L1 模块视图超过密度上限", file=sys.stderr)
        for view in failed:
            joined = "; ".join(view["nodeBudget"]["violations"])
            print(f"  - {view['id']}: {joined}", file=sys.stderr)
        return EXIT_ERROR
    guide_path.parent.mkdir(parents=True, exist_ok=True)
    guide_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for view in manifest["views"]:
        budget = view["nodeBudget"]
        if not budget["passed"]:
            joined = "; ".join(budget["violations"])
            print(f"needs_confirmation: 视图 {view['id']} 未通过密度门禁：{joined}", file=sys.stderr)
    return EXIT_OK


def read_authored_sections(guide_path: Path | None) -> dict[str, object]:
    """读出旧契约里人工撰写的 ``flows`` 与 ``stateMachines``。

    重新生成契约时这两段必须保留：机器能重建视图与诊断，重建不了业务流转。
    旧文件读不出来或结构不对时返回空字典，让新契约照常写出（作者可以再补）。
    """
    if guide_path is None or not guide_path.is_file():
        return {}
    try:
        loaded = json.loads(guide_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    if not isinstance(loaded, dict):
        return {}
    return {key: loaded[key] for key in AUTHORED_SECTIONS if key in loaded}


def self_check(repo: Path, model: Path) -> str:
    """生成后立刻用 drift_checker 对账：草稿必须零漂移，否则就是生成器自己出了错。"""
    try:
        declared = load_declared(model, repo)
        observed = extract_observed(repo)
    except Exception as exc:  # noqa: BLE001 - 任何解析失败都要如实报告而不是崩溃
        return f"PARSE_ERROR ({exc})"
    report = reconcile(repo.as_posix(), model.as_posix(), declared, observed)
    business = {module.name for module in scan(repo).modules}
    drift = [edge for edge in (*report.undeclared_dependency, *report.missing_in_code) if edge.source in business and edge.target in business]
    return "no drift" if not drift else f"DRIFT ({len(drift)} edges)"


if __name__ == "__main__":
    raise SystemExit(main())
