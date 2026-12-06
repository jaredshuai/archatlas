"""``archatlas map --renderer`` 的选择策略。默认必须仍是 v0.1 离线 HTML。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from archatlas.map_viewer.cli import main
from archatlas.map_viewer.likec4_render import Likec4GateError

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"
MODEL = FIXTURE / "arch" / "model.c4"


def test_default_renderer_stays_legacy(tmp_path: Path, monkeypatch, capsys):
    def explode(*_args, **_kwargs):
        raise AssertionError("legacy 路径不应调用 LikeC4")

    monkeypatch.setattr("archatlas.map_viewer.cli.compile_single_file", explode)
    code = main(["--repo", str(FIXTURE), "--model", str(MODEL), "--out", str(tmp_path / "map.html")])

    assert code == 0
    captured = capsys.readouterr()
    assert "renderer=likec4" not in captured.out
    html = (tmp_path / "map.html").read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in html
    assert "http://www.w3.org/2000/svg" in html


def test_auto_falls_back_when_likec4_is_missing(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr("archatlas.map_viewer.cli.resolve_likec4_invocation", lambda: None)
    code = main(
        ["--repo", str(FIXTURE), "--model", str(MODEL), "--out", str(tmp_path / "map.html"), "--renderer", "auto"]
    )

    assert code == 0
    assert "已回退到 legacy" in capsys.readouterr().err
    assert (tmp_path / "map.html").is_file()


def test_auto_does_not_build_the_guide_shell(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr("archatlas.map_viewer.cli.resolve_likec4_invocation", lambda: None)

    def explode(*_args, **_kwargs):
        raise AssertionError("auto 不应构建 guide 薄壳")

    monkeypatch.setattr("archatlas.map_viewer.cli.compile_guide_html", explode)
    code = main(
        ["--repo", str(FIXTURE), "--model", str(MODEL), "--out", str(tmp_path / "map.html"), "--renderer", "auto"]
    )

    assert code == 0
    assert "已回退到 legacy" in capsys.readouterr().err


def test_explicit_guide_without_toolchain_exits_one(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr("archatlas.map_viewer.cli.resolve_likec4_invocation", lambda: None)
    code = main(
        ["--repo", str(FIXTURE), "--model", str(MODEL), "--out", str(tmp_path / "map.html"), "--renderer", "guide"]
    )

    assert code == 1
    assert not (tmp_path / "map.html").exists()
    assert "guide" in capsys.readouterr().err


def test_guide_renderer_reports_its_name(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr("archatlas.map_viewer.cli.resolve_likec4_invocation", lambda: ["likec4"])
    monkeypatch.setattr("archatlas.map_viewer.cli.resolve_package_manager", lambda: ["pnpm"])

    def fake(_model: Path, out: Path):
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("<!DOCTYPE html><html><body>guide</body></html>", encoding="utf-8")
        return {"ok": True}

    monkeypatch.setattr("archatlas.map_viewer.cli.compile_guide_html", fake)
    out = tmp_path / "guide.html"
    code = main(["--repo", str(FIXTURE), "--model", str(MODEL), "--out", str(out), "--renderer", "guide"])

    assert code == 0
    assert "renderer=guide" in capsys.readouterr().out
    assert "guide" in out.read_text(encoding="utf-8")


def test_explicit_likec4_without_cli_exits_one(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr("archatlas.map_viewer.cli.resolve_likec4_invocation", lambda: None)
    code = main(
        ["--repo", str(FIXTURE), "--model", str(MODEL), "--out", str(tmp_path / "map.html"), "--renderer", "likec4"]
    )

    assert code == 1
    assert not (tmp_path / "map.html").exists()
    assert "likec4" in capsys.readouterr().err


def test_likec4_gate_failure_is_nonzero_and_structured(tmp_path: Path, monkeypatch, capsys):
    monkeypatch.setattr("archatlas.map_viewer.cli.resolve_likec4_invocation", lambda: ["likec4"])

    def fail(*_args, **_kwargs):
        raise Likec4GateError("likec4 validate 未通过硬门禁", {"ok": False, "stage": "validate", "hits": [{"pattern": "nested-actor"}]})

    monkeypatch.setattr("archatlas.map_viewer.cli.compile_single_file", fail)
    code = main(
        ["--repo", str(FIXTURE), "--model", str(MODEL), "--out", str(tmp_path / "map.html"), "--renderer", "likec4"]
    )

    assert code == 1
    err = capsys.readouterr().err
    assert "nested-actor" in err
    assert not (tmp_path / "map.html").exists()


def test_unified_cli_help_mentions_new_flags():
    init_help = subprocess.run(
        [sys.executable, "-m", "archatlas.cli", "init", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    map_help = subprocess.run(
        [sys.executable, "-m", "archatlas.cli", "map", "--help"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )

    assert init_help.returncode == 0
    assert "--layered" in init_help.stdout
    assert map_help.returncode == 0
    assert "--renderer" in map_help.stdout
    assert "legacy" in map_help.stdout
    assert "guide" in map_help.stdout
    assert "ReactLikeC4" in map_help.stdout
