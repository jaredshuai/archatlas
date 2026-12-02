"""2D 活地图生成器（spikes/map_viewer）的自动化测试。

每个用例都通过 CLI 子进程或真实生成流水线输出单文件 HTML，再解析内嵌 JSON、CSS 与脚本内容
直接断言，确保离线零外链、证据严格分层、漂移高亮与错误退出码真实可靠。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from spikes.map_viewer.generate import render_html
from tests.test_drift_checker import copy_fixture, insert_lines_after_last_import, model_of, remove_function

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"
WEB_FIXTURE = REPO_ROOT / "examples" / "mini-web"

# 外部脚本 / 样式引用：任何 http(s) 外链都算违规（离线单文件红线）
EXTERNAL_REF = re.compile(r"""(?:src|href)\s*=\s*["']https?://|@import\s+url\(|<link[^>]+https?://""", re.IGNORECASE)
# 漂移渲染逻辑必须存在于内嵌脚本中，而不是只有数据
DRIFT_RENDER_LOGIC = ("undeclared_dependency", "missing_in_code", "alert", "diag")


def generate(repo: Path, out: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "spikes.map_viewer", "--repo", str(repo), "--model", str(model_of(repo)), "--out", str(out)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def embedded_json(html: str) -> dict:
    match = re.search(r'<script id="map-data" type="application/json">(.*?)</script>', html, re.S)
    assert match, "HTML 中缺少内嵌数据块"
    return json.loads(match.group(1).replace("<\\/", "</"))


def inline_script(html: str) -> str:
    scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert scripts, "HTML 中缺少内嵌脚本"
    return scripts[-1]


def _walk_tree(nodes: list[dict]):
    for node in nodes:
        yield node
        yield from _walk_tree(node.get("children", []))


def assert_zero_external_links(html: str) -> None:
    assert not EXTERNAL_REF.search(html), EXTERNAL_REF.search(html).group(0)
    assert "http://" not in html.replace("http://www.w3.org/2000/svg", "")
    assert "https://" not in html


def test_baseline_generates_offline_html_with_modules_and_matched_edges(tmp_path):
    out = tmp_path / "map.html"

    process = generate(FIXTURE, out)

    assert process.returncode == 0, process.stderr
    assert process.stderr == ""
    html = out.read_text(encoding="utf-8")
    assert len(html) > 10_000  # 单文件含模板 + 脚本 + 数据，不可能太小
    assert "<!DOCTYPE html>" in html
    assert_zero_external_links(html)

    # 箭头着色 CSS 直接命中 <defs> 里的 marker ID，而不是失效的后代选择器
    for marker_selector in ("#arrow-ok path", "#arrow-bad path", "#arrow-warn path", "#arrow-intra path"):
        assert marker_selector in html
    assert ".edge marker path" not in html

    data = embedded_json(html)
    assert [module["name"] for module in data["modules"]] == ["inventory", "notifications", "orders", "payments", "shared"]
    assert data["summary"] == {
        "declared": 8,
        "observed": 8,
        "matched": 8,
        "undeclared_dependency": 0,
        "missing_in_code": 0,
        "not_reconciled": 5,
    }
    assert data["hasDrift"] is False
    matched = [edge for edge in data["edges"] if edge["status"] == "matched"]
    assert len(matched) == 8
    for edge in matched:
        assert edge["declared"] and edge["observed"]  # 每条 matched 边都带双层证据

    # 模块与子元素 description 必须真实提取，禁止空洞 or None 断言
    orders = next(module for module in data["modules"] if module["name"] == "orders")
    assert orders["description"] is None
    assert orders["elementCount"] == 4  # api / place_order / order_book + orders 自身
    payments = next(module for module in data["modules"] if module["name"] == "payments")
    assert payments["description"] == "封装外部支付渠道并对账；只依赖 shared"
    by_fqn = {node["fqn"]: node for node in _walk_tree(data["tree"])}
    assert by_fqn["minishop.orders.place_order"]["description"] == "下单编排：预占库存、扣款、通知顾客"
    assert any(relation["source"].endswith("orders.api") for relation in data["intraRelations"])

    # 模块内关系不得伪装成 matched
    script = inline_script(html)
    assert 'status: "intra"' in script
    assert "intra: true" in script
    assert 'status: "matched", declared: [{ source: relation.source' not in script


def test_typescript_fixture_generates_offline_html(tmp_path):
    out = tmp_path / "web-map.html"

    process = generate(WEB_FIXTURE, out)

    assert process.returncode == 0, process.stderr
    html = out.read_text(encoding="utf-8")
    assert_zero_external_links(html)
    data = embedded_json(html)
    assert [module["name"] for module in data["modules"]] == ["account", "catalog", "checkout", "shared"]
    assert data["summary"]["matched"] == 5
    assert data["hasDrift"] is False


def test_injected_undeclared_dependency_is_rendered_as_drift(tmp_path):
    repo = copy_fixture(tmp_path)
    target = repo / "inventory" / "stock.py"
    injected_line = insert_lines_after_last_import(
        target,
        [
            "",
            "",
            "def sync_payment_status(order_id: str) -> None:",
            '    """故意越界：库存域直接调用支付域。"""',
            "    from payments.gateway import PaymentGateway",
            "    PaymentGateway().refund(order_id)",
        ],
    )
    out = tmp_path / "map.html"

    process = generate(repo, out)

    assert process.returncode == 0, process.stderr
    html = out.read_text(encoding="utf-8")
    data = embedded_json(html)
    assert data["hasDrift"] is True
    assert data["summary"]["undeclared_dependency"] == 1
    (edge,) = [edge for edge in data["edges"] if edge["status"] == "undeclared_dependency"]
    assert (edge["source"], edge["target"]) == ("inventory", "payments")
    (evidence,) = edge["observed"]
    assert (evidence["file"], evidence["line"], evidence["statement"]) == (
        "inventory/stock.py",
        injected_line + 4,
        "from payments.gateway import PaymentGateway",
    )
    assert edge["declared"] == []  # 违规边没有模型声明
    script = inline_script(html)
    for token in DRIFT_RENDER_LOGIC:
        assert token in script, token
    assert ".edge.undeclared_dependency" in html  # 红色高亮样式
    assert "stroke-dasharray" in html and ".edge.missing_in_code" in html  # 虚线样式


def test_removed_dependency_is_rendered_as_missing_in_code(tmp_path):
    repo = copy_fixture(tmp_path)
    remove_function(repo / "orders" / "service.py", "_notify")
    out = tmp_path / "map.html"

    process = generate(repo, out)

    assert process.returncode == 0, process.stderr
    data = embedded_json(out.read_text(encoding="utf-8"))
    assert data["hasDrift"] is True
    assert data["summary"]["missing_in_code"] == 1
    (edge,) = [edge for edge in data["edges"] if edge["status"] == "missing_in_code"]
    assert (edge["source"], edge["target"]) == ("orders", "notifications")
    assert edge["observed"] == []  # 代码里没有证据
    (declaration,) = edge["declared"]
    assert declaration["source"] == "minishop.orders.place_order"
    assert declaration["target"] == "minishop.notifications.dispatcher"
    assert data["summary"]["undeclared_dependency"] == 0  # 没有牵连出误报


def test_invalid_paths_and_missing_args_exit_with_error(tmp_path):
    process = subprocess.run(
        [sys.executable, "-m", "spikes.map_viewer", "--repo", str(tmp_path / "nope"), "--model", "x.c4", "--out", str(tmp_path / "x.html")],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert process.returncode == 1
    assert "error:" in process.stderr
    assert not (tmp_path / "x.html").exists()

    missing_arg = subprocess.run(
        [sys.executable, "-m", "spikes.map_viewer", "--repo", str(FIXTURE)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert missing_arg.returncode == 1
    assert "error:" in missing_arg.stderr


def test_broken_js_source_and_non_utf8_model_exit_with_error(tmp_path):
    repo = copy_fixture(tmp_path / "js")
    (repo / "orders" / "broken.ts").write_text("import { x } from '../payments/x\n", encoding="utf-8")
    p_js = generate(repo, tmp_path / "js.html")
    assert p_js.returncode == 1
    assert "error:" in p_js.stderr

    repo2 = copy_fixture(tmp_path / "bad_c4")
    model_of(repo2).write_bytes(b"\xff\xfe\x00\x00not-utf8")
    p_c4 = generate(repo2, tmp_path / "c4.html")
    assert p_c4.returncode == 1
    assert "error:" in p_c4.stderr


def test_literal_script_placeholder_in_data_does_not_corrupt_html():
    payload = {
        "repo": "examples/mini-shop",
        "model": "examples/mini-shop/arch/model.c4",
        "modules": [{"name": "orders", "fqn": "minishop.orders", "description": "contains __SCRIPT__ literal", "elementCount": 1}],
        "edges": [],
        "summary": {"declared": 0, "observed": 0, "matched": 0, "undeclared_dependency": 0, "missing_in_code": 0, "not_reconciled": 0},
        "hasDrift": False,
        "notReconciled": [],
        "tree": [],
        "intraRelations": [],
    }
    html = render_html(payload)
    parsed = embedded_json(html)
    assert parsed["modules"][0]["description"] == "contains __SCRIPT__ literal"
    assert "ArchAtlas 2D 活地图" in inline_script(html)
