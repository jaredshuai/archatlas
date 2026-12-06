"""LikeC4 1.61.1 的假绿扫描和离线外链审计。

编译器用注入的 runner，不访问网络。真实 ``npx`` 不在这组测试里。
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from archatlas.likec4_gate.false_green import scan_likec4_streams
from archatlas.likec4_gate.offline import (
    audit_offline_html,
    neutralize_external_css_urls,
    neutralize_external_dynamic_imports,
)
from archatlas.map_viewer.generate import generate
from archatlas.map_viewer.likec4_render import Likec4GateError, compile_single_file, run_subprocess

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"
MODEL = FIXTURE / "arch" / "model.c4"

CLEAN_JSON = json.dumps({"valid": True, "errors": [], "warnings": [], "stats": {"totalErrors": 0, "totalWarnings": 0}})
NESTED_ACTOR = "Sequence view does not support nested actors\n✅ Valid (1 files)\n"
CHUNK_WARNING = "(!) Some chunks are larger than 500 kB after minification.\n"
FONT_HTML = """<!DOCTYPE html><html><head><style>
@font-face{font-family:X;src:url(https://cdn.jsdelivr.net/fontsource/fonts/ibm-plex-sans/latin-400-normal.woff2)}
@font-face{font-family:X;src:url("https://cdn.jsdelivr.net/fontsource/fonts/ibm-plex-sans/latin-400-normal.woff")}
</style></head><body><script>var archatlas = 1;</script>
<svg xmlns="http://www.w3.org/2000/svg"></svg></body></html>"""


class _Finished:
    """测试用的命令结果，只保留编译通道会读的三个字段。"""

    def __init__(self, code: int, stdout: str = "", stderr: str = "") -> None:
        self.returncode = code
        self.stdout = stdout
        self.stderr = stderr


def test_nested_actor_false_green_is_a_failure_even_when_json_says_valid():
    report = scan_likec4_streams(CLEAN_JSON, NESTED_ACTOR, 0)

    assert report.ok is False
    assert report.json_valid is True
    assert report.total_errors == 0
    assert any(hit.pattern == "nested-actor" and hit.stream == "stderr" for hit in report.hits)


def test_clean_validate_json_and_chunk_warning_pass():
    report = scan_likec4_streams(CLEAN_JSON + "\n✅ Valid (1 files)\n", CHUNK_WARNING, 0)

    assert report.ok is True
    assert report.hits == ()


def test_nonzero_exit_and_json_error_count_fail_without_relying_on_prose():
    assert scan_likec4_streams("", "", 1).ok is False
    invalid = json.dumps({"valid": True, "errors": [], "stats": {"totalErrors": 2}})
    assert scan_likec4_streams(invalid, "", 0).ok is False
    rejected = json.dumps({"valid": False, "errors": [{"message": "Could not resolve 'missing'"}]})
    report = scan_likec4_streams(rejected, "", 0)
    assert report.ok is False
    assert report.json_valid is False


def test_parent_child_and_unresolved_text_are_hits():
    stderr = "Invalid parent-child relationship\nCould not resolve element 'x'\nInvalid reference to 'y'\n"
    report = scan_likec4_streams("", stderr, 0)

    patterns = {hit.pattern for hit in report.hits}
    assert {"invalid-parent-child", "unresolved", "invalid-reference"} <= patterns


def test_css_font_url_is_an_offline_hit_and_can_be_neutralized():
    hits = audit_offline_html(FONT_HTML)

    assert any(hit.kind == "css-url-http" and "jsdelivr" in hit.excerpt for hit in hits)
    cleaned = neutralize_external_css_urls(FONT_HTML)
    assert audit_offline_html(cleaned) == ()
    assert "https://cdn.jsdelivr.net" not in cleaned
    assert 'xmlns="http://www.w3.org/2000/svg"' in cleaned


def test_script_src_and_href_http_fail_offline_audit():
    html = '<html><script src="app.js"></script><a href="https://example.com">x</a><img src="http://example.com/a.png"></html>'
    kinds = {hit.kind for hit in audit_offline_html(html)}

    assert kinds == {"script-src", "href-http", "src-http"}


def test_dynamic_https_import_inside_inline_script_is_an_offline_hit():
    quoted = '<html><body><script>const mod = import("https://cdn.example/mod.js");</script></body></html>'
    ticked = "<html><body><script>import(`https://cdn.example/mod.js`)</script></body></html>"

    assert any(hit.kind == "dynamic-import-http" for hit in audit_offline_html(quoted))
    assert any(hit.kind == "dynamic-import-http" for hit in audit_offline_html(ticked))


MERMAID_HTML = """<!DOCTYPE html><html><body><script>
const load = import("https://cdn.jsdelivr.net/npm/mermaid@11.4.0/dist/mermaid.esm.min.mjs");
const other = import('https://cdn.jsdelivr.net/npm/mermaid@11.4.0/dist/mermaid.esm.min.mjs');
</script></body></html>"""


def test_mermaid_cdn_import_is_rewritten_before_audit_and_other_imports_stay_blocked():
    hits = audit_offline_html(MERMAID_HTML)
    assert any(hit.kind == "dynamic-import-http" for hit in hits)

    cleaned = neutralize_external_dynamic_imports(MERMAID_HTML)
    assert "cdn.jsdelivr.net/npm/mermaid@" not in cleaned
    assert "离线未打包 mermaid" in cleaned or "%E7%A6%BB%E7%BA%BF%E6%9C%AA%E6%89%93%E5%8C%85%20mermaid" in cleaned
    assert audit_offline_html(cleaned) == ()

    unknown = '<html><script>import("https://cdn.example/mod.js")</script></html>'
    kept = neutralize_external_dynamic_imports(unknown)
    assert "https://cdn.example/mod.js" in kept
    assert any(hit.kind == "dynamic-import-http" for hit in audit_offline_html(kept))


def test_relative_dynamic_import_is_not_an_offline_hit():
    html = '<html><body><script>const mod = import("./local.js");</script></body></html>'

    assert audit_offline_html(html) == ()


def test_subprocess_timeout_becomes_a_structured_gate_error(monkeypatch):
    def boom(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(cmd="likec4", timeout=300)

    monkeypatch.setattr("archatlas.map_viewer.likec4_render.subprocess.run", boom)

    with pytest.raises(Likec4GateError) as caught:
        run_subprocess(["likec4", "validate"], Path("."))

    assert caught.value.report["stage"] == "timeout"
    assert caught.value.report["ok"] is False


def test_script_src_template_inside_inline_script_is_not_an_external_tag():
    html = """<!DOCTYPE html><html><body>
<script>var t = `   <script type="module" src="\\${c.href}"><\\/script> `;</script>
</body></html>"""

    assert audit_offline_html(html) == ()


def test_legacy_map_html_passes_the_offline_audit(tmp_path: Path):
    out = tmp_path / "map.html"
    generate(FIXTURE, MODEL, out)

    assert audit_offline_html(out.read_text(encoding="utf-8")) == ()


def test_compile_stops_on_false_green_and_does_not_write(tmp_path: Path):
    calls: list[list[str]] = []

    def runner(argv: list[str], cwd: Path) -> _Finished:
        calls.append(argv)
        return _Finished(0, CLEAN_JSON, NESTED_ACTOR)

    out = tmp_path / "out.html"
    with pytest.raises(Likec4GateError) as caught:
        compile_single_file(MODEL, out, runner=runner, invocation=["npx", "-y", "likec4@1.61.1"])

    assert caught.value.report["stage"] == "validate"
    assert any(hit["pattern"] == "nested-actor" for hit in caught.value.report["hits"])
    assert not out.exists()
    assert calls and "build" not in calls[0]


def test_compile_strips_font_urls_before_writing(tmp_path: Path):
    def runner(argv: list[str], cwd: Path) -> _Finished:
        if "build" in argv:
            out_dir = Path(argv[argv.index("-o") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "index.html").write_text(FONT_HTML, encoding="utf-8")
            return _Finished(0, "", CHUNK_WARNING)
        if "--version" in argv:
            return _Finished(0, "1.61.1\n")
        return _Finished(0, CLEAN_JSON, "✅ Valid (1 files)\n")

    out = tmp_path / "nested" / "map.html"
    report = compile_single_file(MODEL, out, runner=runner, invocation=["likec4"])

    assert report["ok"] is True
    text = out.read_text(encoding="utf-8")
    assert "cdn.jsdelivr.net" not in text
    assert audit_offline_html(text) == ()


def test_compile_rewrites_mermaid_import_before_the_offline_audit(tmp_path: Path):
    bundled = FONT_HTML.replace(
        "<body>",
        '<body><script>import("https://cdn.jsdelivr.net/npm/mermaid@11.4.0/dist/mermaid.esm.min.mjs")</script>',
        1,
    )

    def runner(argv: list[str], cwd: Path) -> _Finished:
        if "build" in argv:
            out_dir = Path(argv[argv.index("-o") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "index.html").write_text(bundled, encoding="utf-8")
            return _Finished(0, "", CHUNK_WARNING)
        return _Finished(0, CLEAN_JSON, "✅ Valid (1 files)\n")

    out = tmp_path / "map.html"
    report = compile_single_file(MODEL, out, runner=runner, invocation=["npx", "-y", "likec4@1.61.1"])

    assert report["ok"] is True
    text = out.read_text(encoding="utf-8")
    assert "cdn.jsdelivr.net" not in text
    assert audit_offline_html(text) == ()


def test_compile_rejects_script_src_after_font_cleanup(tmp_path: Path):
    dirty = FONT_HTML.replace("<body>", '<body><script src="https://cdn.example/app.js"></script>', 1)

    def runner(argv: list[str], cwd: Path) -> _Finished:
        if "build" in argv:
            out_dir = Path(argv[argv.index("-o") + 1])
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "index.html").write_text(dirty, encoding="utf-8")
            return _Finished(0, "", "")
        return _Finished(0, CLEAN_JSON, "")

    out = tmp_path / "map.html"
    with pytest.raises(Likec4GateError) as caught:
        compile_single_file(MODEL, out, runner=runner, invocation=["npx", "-y", "likec4@1.61.1"])

    assert caught.value.report["stage"] == "offline"
    assert not out.exists()
