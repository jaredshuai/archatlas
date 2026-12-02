"""2D 活地图生成器（spikes/map_viewer）的自动化测试。

用例 1–3 对应任务单的三个验收点：基线生成、注入违规依赖、删除依赖。
每个用例都通过 CLI 子进程生成 HTML，再解析内嵌 JSON 与脚本内容直接断言，避免只测到内部函数。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from tests.test_drift_checker import copy_fixture, insert_lines_after_last_import, model_of, remove_function

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"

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


def test_baseline_generates_offline_html_with_modules_and_matched_edges(tmp_path):
    out = tmp_path / "map.html"

    process = generate(FIXTURE, out)

    assert process.returncode == 0, process.stderr
    assert process.stderr == ""
    html = out.read_text(encoding="utf-8")
    assert len(html) > 10_000  # 单文件含模板 + 脚本 + 数据，不可能太小
    assert "<!DOCTYPE html>" in html
    # 零外链：不加载任何 CDN 脚本 / 样式 / 字体
    assert not EXTERNAL_REF.search(html), EXTERNAL_REF.search(html).group(0)
    assert "http://" not in html.replace("http://www.w3.org/2000/svg", "")  # SVG 命名空间不是网络请求
    assert "https://" not in html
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
    # 模块描述来自模型 description；下钻用的元素树与模块内关系也在
    orders = next(module for module in data["modules"] if module["name"] == "orders")
    assert orders["description"] == "下单编排：预占库存、扣款、通知顾客" or orders["description"] is None
    assert orders["elementCount"] == 4  # api / place_order / order_book + orders 自身
    assert any(relation["source"].endswith("orders.api") for relation in data["intraRelations"])
    assert data["tree"], "缺少元素树"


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
    # 漂移渲染逻辑确实存在于脚本中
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


def test_invalid_paths_exit_with_error(tmp_path):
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
