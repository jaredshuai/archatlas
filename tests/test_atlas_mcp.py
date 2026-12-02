"""最小只读 MCP Server（spikes/atlas_mcp）的自动化测试。

用例 1–2 直接调用 server.handle_message，验证协议层；用例 3–5 在夹具副本上验证三个工具的
语义；用例 6 启动真实子进程，走 stdin/stdout 校验 JSON-RPC 链路（含 Content-Length 分帧）。
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from spikes.atlas_mcp import server
from tests.test_drift_checker import copy_fixture, insert_lines_after_last_import, model_of

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURE = REPO_ROOT / "examples" / "mini-shop"

TOOL_NAMES = ["get_architecture_overview", "get_module_context", "check_drift"]


# ---- 辅助 ----


def call(name: str, arguments: dict) -> dict:
    """通过 handle_message 调用工具，返回 MCP result（含 content / structuredContent / isError）。"""
    responses = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    )
    (response,) = responses
    assert "error" not in response, response
    return response["result"]


def payload(result: dict) -> dict:
    assert result["content"][0]["type"] == "text"
    return json.loads(result["content"][0]["text"])


def fixture_args() -> dict:
    return {"repo": str(FIXTURE), "model": str(model_of(FIXTURE))}


# ---- 用例 1：握手与发现 ----


def test_initialize_negotiates_protocol_and_tools_capability():
    (response,) = server.handle_message(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}}}
    )

    assert response["jsonrpc"] == "2.0"
    assert response["id"] == 1
    result = response["result"]
    assert result["protocolVersion"] == server.PROTOCOL_VERSION
    assert result["capabilities"] == {"tools": {"listChanged": False}}
    assert result["serverInfo"]["name"] == "archatlas-mcp"


def test_initialized_notification_gets_no_response():
    assert server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) == []


def test_tools_list_exposes_three_readonly_tools_with_json_schema():
    (response,) = server.handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})

    tools = response["result"]["tools"]
    assert [tool["name"] for tool in tools] == TOOL_NAMES
    for tool in tools:
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert {"repo", "model"} <= set(schema["required"])
        assert schema["properties"]["repo"]["type"] == "string"
        assert schema["properties"]["model"]["type"] == "string"
        assert "只读" in tool["description"]
    module_schema = next(tool for tool in tools if tool["name"] == "get_module_context")["inputSchema"]
    assert module_schema["required"] == ["repo", "model", "module"]
    assert module_schema["properties"]["module"]["type"] == "string"


def test_unknown_method_is_jsonrpc_method_not_found():
    (response,) = server.handle_message({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})

    assert response["error"]["code"] == -32601
    assert "resources/list" in response["error"]["message"]


# ---- 用例 2：get_architecture_overview ----


def test_overview_reports_five_modules_and_zero_drift_on_fixture():
    result = call("get_architecture_overview", fixture_args())

    assert result["isError"] is False
    data = payload(result)
    assert data["modules"] == ["inventory", "notifications", "orders", "payments", "shared"]
    assert data["summary"] == {
        "declared": 8,
        "observed": 8,
        "matched": 8,
        "undeclared_dependency": 0,
        "missing_in_code": 0,
    }
    assert data["has_drift"] is False
    assert len(data["edges"]) == 8
    assert data == result["structuredContent"]  # content 文本与 structuredContent 一致


# ---- 用例 3：get_module_context ----


def test_module_context_returns_precise_incoming_outgoing_edges_with_file_line():
    data = payload(call("get_module_context", {**fixture_args(), "module": "orders"}))

    assert data["module"] == "orders"
    assert data["incoming"] == []  # 基线里没有模块依赖 orders
    assert [(edge["target"], edge["status"]) for edge in data["outgoing"]] == [
        ("inventory", "matched"),
        ("notifications", "matched"),
        ("payments", "matched"),
        ("shared", "matched"),
    ]
    payments = next(edge for edge in data["outgoing"] if edge["target"] == "payments")
    assert [(item["source"], item["target"], item["title"]) for item in payments["declared"]] == [
        ("minishop.orders.place_order", "minishop.payments.payment_gateway", "charges")
    ]
    assert [(item["file"], item["line"], item["statement"]) for item in payments["observed"]] == [
        ("orders/service.py", 4, "from payments.gateway import PaymentGateway")
    ]
    # 行号直接对着源码核对
    line = (FIXTURE / "orders" / "service.py").read_text(encoding="utf-8").splitlines()[3]
    assert line.strip() == "from payments.gateway import PaymentGateway"
    # 入边的方向语义：inventory 的入边应包含来自 orders 的依赖
    inventory = payload(call("get_module_context", {**fixture_args(), "module": "inventory"}))
    assert [(edge["source"], edge["target"], edge["status"]) for edge in inventory["incoming"]] == [("orders", "inventory", "matched")]


def test_module_context_rejects_unknown_module_instead_of_guessing():
    result = call("get_module_context", {**fixture_args(), "module": "ghost"})

    assert result["isError"] is True
    error = payload(result)["error"]
    assert "ghost" in error
    assert "orders" in error  # 列出可用模块，帮助调用方纠正


# ---- 用例 4：check_drift ----


def test_check_drift_reports_injected_undeclared_dependency_with_file_line(tmp_path):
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

    data = payload(call("check_drift", {"repo": str(repo), "model": str(model_of(repo))}))

    assert data["has_drift"] is True
    assert data["summary"]["undeclared_dependency"] == 1
    assert [(edge["source"], edge["target"]) for edge in data["undeclared_dependency"]] == [("inventory", "payments")]
    (evidence,) = data["undeclared_dependency"][0]["observed"]
    assert (evidence["file"], evidence["line"], evidence["statement"]) == (
        "inventory/stock.py",
        injected_line + 4,
        "from payments.gateway import PaymentGateway",
    )
    assert data["missing_in_code"] == []
    assert len(data["matched"]) == 8  # 原有依赖仍然 matched，没有牵连误报


def test_check_drift_returns_full_report_shape():
    data = payload(call("check_drift", fixture_args()))

    assert set(data) == {"repo", "model", "modules", "summary", "has_drift", "matched", "undeclared_dependency", "missing_in_code", "not_reconciled"}
    assert data["not_reconciled"]  # 外部参与者与模块内关系列入 not_reconciled 而非静默丢弃


# ---- 路径安全边界 ----


@pytest.mark.parametrize(
    ("arguments", "fragment"),
    [
        ({"repo": "does/not/exist", "model": str(model_of(FIXTURE))}, "repo 不是存在的目录"),
        ({"repo": str(FIXTURE), "model": "does/not/exist.c4"}, "model 不是存在的文件"),
        ({"repo": "", "model": str(model_of(FIXTURE))}, "repo 必须是非空字符串"),
        ({"model": str(model_of(FIXTURE))}, "repo 必须是非空字符串"),
    ],
)
def test_invalid_paths_return_is_error_without_guessing(arguments, fragment):
    result = call("get_architecture_overview", arguments)

    assert result["isError"] is True
    assert fragment in payload(result)["error"]


def test_unparsable_model_is_a_tool_error_not_a_crash(tmp_path):
    repo = copy_fixture(tmp_path)
    model_of(repo).write_text("model {\n  orders.service ->\n}\n", encoding="utf-8")

    result = call("check_drift", {"repo": str(repo), "model": str(model_of(repo))})

    assert result["isError"] is True
    assert "对账没有完成" in payload(result)["error"]


def test_unknown_tool_name_is_a_tool_error():
    result = call("format_drive", {})

    assert result["isError"] is True
    assert "未知工具" in payload(result)["error"]


# ---- 用例 5：子进程 stdio 真实链路 ----


def frame(message: dict) -> bytes:
    body = json.dumps(message).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n%s" % (len(body), body)


def test_stdio_subprocess_round_trip_with_content_length_and_line_framing(tmp_path):
    repo = copy_fixture(tmp_path)
    insert_lines_after_last_import(repo / "inventory" / "stock.py", ["from payments.gateway import PaymentGateway"])
    arguments = {"repo": str(repo), "model": str(model_of(repo))}
    framed = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "check_drift", "arguments": arguments}},
    ]
    last = {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "get_module_context", "arguments": {**arguments, "module": "payments"}}}
    # 前 4 条用 Content-Length 分帧，最后一条用按行 JSON：两种分帧在同一连接里混用
    stdin = b"".join(frame(request) for request in framed) + (json.dumps(last) + "\n").encode("utf-8")

    # 用字节模式写入：Content-Length 是字节数，文本模式会改写换行导致帧长不符
    process = subprocess.run(
        [sys.executable, "-m", "spikes.atlas_mcp"],
        cwd=REPO_ROOT,
        input=stdin,
        capture_output=True,
        check=False,
    )

    assert process.returncode == 0
    assert process.stderr == b""
    messages = [json.loads(line) for line in process.stdout.decode("utf-8").splitlines()]
    by_id = {message["id"]: message for message in messages}
    assert [message["id"] for message in messages] == [1, 2, 3, 4]  # 通知没有响应
    assert by_id[1]["result"]["serverInfo"]["name"] == "archatlas-mcp"
    assert [tool["name"] for tool in by_id[2]["result"]["tools"]] == TOOL_NAMES
    drift = by_id[3]["result"]["structuredContent"]
    assert drift["has_drift"] is True
    assert [(edge["source"], edge["target"]) for edge in drift["undeclared_dependency"]] == [("inventory", "payments")]
    (evidence,) = drift["undeclared_dependency"][0]["observed"]
    assert evidence["file"] == "inventory/stock.py"
    assert evidence["statement"] == "from payments.gateway import PaymentGateway"
    # 注入的 import 行号与副本源码逐行核对
    assert (repo / evidence["file"]).read_text(encoding="utf-8").splitlines()[evidence["line"] - 1].strip() == evidence["statement"]
    payments = by_id[4]["result"]["structuredContent"]
    assert payments["module"] == "payments"
    assert [(edge["source"], edge["status"]) for edge in payments["incoming"]] == [("orders", "matched"), ("inventory", "undeclared_dependency")]


def test_stdio_subprocess_survives_malformed_json_and_answers_next_request():
    stdin = b'{"jsonrpc": "2.0", "id": "broken"\n' + (json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"}) + "\n").encode("utf-8")

    process = subprocess.run(
        [sys.executable, "-m", "spikes.atlas_mcp"],
        cwd=REPO_ROOT,
        input=stdin,
        capture_output=True,
        check=False,
    )

    assert process.returncode == 0
    messages = [json.loads(line) for line in process.stdout.decode("utf-8").splitlines()]
    assert messages[0]["error"]["code"] == -32700
    assert messages[1] == {"jsonrpc": "2.0", "id": 7, "result": {}}


# ---- 只读保证：工具调用不改动任何输入文件 ----


def test_tools_never_modify_inputs(tmp_path):
    repo = copy_fixture(tmp_path)
    snapshot = {path.relative_to(repo): path.read_bytes() for path in repo.rglob("*") if path.is_file()}

    for name in TOOL_NAMES:
        arguments = {"repo": str(repo), "model": str(model_of(repo))}
        if name == "get_module_context":
            arguments["module"] = "orders"
        call(name, arguments)

    assert {path.relative_to(repo): path.read_bytes() for path in repo.rglob("*") if path.is_file()} == snapshot
