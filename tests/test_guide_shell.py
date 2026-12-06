"""薄导览壳：源码约束和注入 runner 的构建通道。不启动 Vite，也不访问网络。"""
from __future__ import annotations

from pathlib import Path

import pytest

from archatlas.map_viewer.guide_render import compile_guide_html, synthesize_guide_manifest
from archatlas.map_viewer.likec4_render import Likec4GateError

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"
MODEL = FIXTURE / "arch" / "model.c4"
SHELL_SRC = REPO_ROOT / "src" / "archatlas" / "guide_shell" / "src"


class _Finished:
    """测试用命令结果。"""

    def __init__(self, code: int, stdout: str = "", stderr: str = "") -> None:
        self.returncode = code
        self.stdout = stdout
        self.stderr = stderr


def test_shell_uses_documented_reactlikec4_props():
    text = "\n".join(path.read_text(encoding="utf-8") for path in SHELL_SRC.rglob("*.tsx"))

    assert "injectFontCss={false}" in text
    assert "onNavigateTo" in text
    assert "onNodeClick" in text
    assert "showDiagramTitle" not in text
    assert "onEdgeHover" not in text


def test_synthesize_reads_mini_shop_view_titles():
    manifest = synthesize_guide_manifest(MODEL)

    index = next(view for view in manifest["views"] if view["id"] == "index")
    assert "总图" in index["title"]
    assert index["layer"] == "overview"
    assert "minishop" in index["nodeIds"]
    assert "shopper" in index["nodeIds"]
    assert "minishop.orders" in index["nodeIds"]
    assert "minishop.orders.api" not in index["nodeIds"]
    assert index["nodeBudget"]["actualNodes"] == len(index["nodeIds"])
    orders = next(view for view in manifest["views"] if view["id"] == "orders")
    assert "minishop.orders" in orders["nodeIds"]
    assert "minishop.orders.api" in orders["nodeIds"]
    assert "minishop.orders.place_order" in orders["nodeIds"]
    assert "shopper" in orders["nodeIds"]
    assert "minishop.payments.payment_gateway" in orders["nodeIds"]
    node = manifest["nodes"]["minishop.orders"]
    assert node["displayName"] == "订单域"
    assert node["evidence"] == "inferred"
    assert "confirmed" not in str(manifest)


def test_compile_guide_audits_before_writing(tmp_path: Path):
    shell = tmp_path / "shell"
    shell.mkdir()
    (shell / "package.json").write_text("{}\n", encoding="utf-8")
    (shell / "node_modules" / "vite").mkdir(parents=True)
    out = tmp_path / "guide.html"

    def runner(argv: list[str], cwd: Path, env=None, timeout=None) -> _Finished:
        del cwd, timeout
        if "gen" in argv:
            Path(argv[argv.index("-o") + 1]).write_text("export {}\n", encoding="utf-8")
            return _Finished(0, "", "")
        if env and "vite" in argv:
            dist = Path(env["ARCHATLAS_OUTDIR"])
            dist.mkdir(parents=True, exist_ok=True)
            (dist / "index.html").write_text("<!DOCTYPE html><html><body>guide</body></html>", encoding="utf-8")
            return _Finished(0, "", "")
        return _Finished(0, "", "")

    report = compile_guide_html(
        MODEL,
        out,
        runner=runner,
        shell_dir=shell,
        invocation=["likec4"],
        package_manager=["pnpm"],
    )

    assert report["renderer"] == "guide"
    assert "guide" in out.read_text(encoding="utf-8")


def test_compile_guide_rewrites_mermaid_import(tmp_path: Path):
    shell = tmp_path / "shell"
    shell.mkdir()
    (shell / "package.json").write_text("{}\n", encoding="utf-8")
    (shell / "node_modules" / "vite").mkdir(parents=True)
    out = tmp_path / "guide.html"

    def runner(argv: list[str], cwd: Path, env=None, timeout=None) -> _Finished:
        del cwd, timeout
        if "gen" in argv:
            Path(argv[argv.index("-o") + 1]).write_text("export {}\n", encoding="utf-8")
            return _Finished(0, "", "")
        dist = Path(env["ARCHATLAS_OUTDIR"])
        dist.mkdir(parents=True, exist_ok=True)
        (dist / "index.html").write_text(
            '<html><script>import("https://cdn.jsdelivr.net/npm/mermaid@11.4.0/dist/mermaid.esm.min.mjs")</script></html>',
            encoding="utf-8",
        )
        return _Finished(0, "", "")

    report = compile_guide_html(
        MODEL,
        out,
        runner=runner,
        shell_dir=shell,
        invocation=["likec4"],
        package_manager=["pnpm"],
    )

    text = out.read_text(encoding="utf-8")
    assert report["renderer"] == "guide"
    assert "cdn.jsdelivr.net" not in text
    assert "data:text/javascript" in text


def test_compile_guide_refuses_external_script(tmp_path: Path):
    shell = tmp_path / "shell"
    shell.mkdir()
    (shell / "package.json").write_text("{}\n", encoding="utf-8")
    (shell / "node_modules" / "vite").mkdir(parents=True)
    out = tmp_path / "guide.html"

    def runner(argv: list[str], cwd: Path, env=None, timeout=None) -> _Finished:
        del cwd, timeout
        if "gen" in argv:
            Path(argv[argv.index("-o") + 1]).write_text("export {}\n", encoding="utf-8")
            return _Finished(0, "", "")
        dist = Path(env["ARCHATLAS_OUTDIR"])
        dist.mkdir(parents=True, exist_ok=True)
        (dist / "index.html").write_text(
            '<html><script src="https://cdn.example/app.js"></script></html>',
            encoding="utf-8",
        )
        return _Finished(0, "", "")

    with pytest.raises(Likec4GateError) as caught:
        compile_guide_html(
            MODEL,
            out,
            runner=runner,
            shell_dir=shell,
            invocation=["likec4"],
            package_manager=["pnpm"],
        )

    assert caught.value.report["stage"] == "offline"
    assert not out.exists()
