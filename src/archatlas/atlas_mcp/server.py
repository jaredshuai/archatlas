"""MCP 消息分发与三个只读工具的实现。与传输层解耦，便于直接单元测试。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from archatlas.drift_checker.model import ModelError, load_declared
from archatlas.drift_checker.observed import SourceError, extract_observed
from archatlas.drift_checker.report import Report, reconcile

PROTOCOL_VERSION = "2025-06-18"
SERVER_INFO = {"name": "archatlas-mcp", "version": "0.1.1"}

# JSON-RPC 错误码
_PARSE_ERROR = -32700
_INVALID_REQUEST = -32600
_METHOD_NOT_FOUND = -32601
_INVALID_PARAMS = -32602
_INTERNAL_ERROR = -32603

# 工具级错误：路径不存在 / 模块不存在 / 模型无法解析。按 MCP 约定放进 result.isError，
# 而不是 JSON-RPC error，让客户端把消息原样展示给模型而不是中断会话。
TOOL_ERROR_EXIT = 1


class ToolError(Exception):
    """工具参数或输入有问题；消息会原样返回给调用方。"""


def _repo_and_model(arguments: dict[str, Any]) -> tuple[Path, Path]:
    """校验 repo / model 路径：必须存在，repo 必须是目录，model 必须是文件。拒绝猜测。"""
    repo_raw = arguments.get("repo")
    model_raw = arguments.get("model")
    if not isinstance(repo_raw, str) or not repo_raw.strip():
        raise ToolError("参数 repo 必须是非空字符串（源码根目录）")
    if not isinstance(model_raw, str) or not model_raw.strip():
        raise ToolError("参数 model 必须是非空字符串（LikeC4 模型文件 .c4）")
    repo = Path(repo_raw)
    model = Path(model_raw)
    if not repo.is_dir():
        raise ToolError(f"repo 不是存在的目录：{repo_raw}")
    if not model.is_file():
        raise ToolError(f"model 不是存在的文件：{model_raw}")
    return repo, model


def _reconcile(repo: Path, model: Path) -> Report:
    """运行确定性对账；模型或源码无法解析时转成 ToolError，而不是让进程崩溃。"""
    try:
        declared = load_declared(model, repo)
        observed = extract_observed(repo)
    except (OSError, UnicodeError, SyntaxError, ModelError, SourceError) as exc:
        raise ToolError(f"对账没有完成：{exc}") from exc
    return reconcile(repo.as_posix(), model.as_posix(), declared, observed)


# ---- 工具 schema ----

_COMMON_REPO = {
    "type": "string",
    "description": "源码根目录（存在的一级目录即模块）。",
}
_COMMON_MODEL = {
    "type": "string",
    "description": "LikeC4 模型文件路径（.c4）。",
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_architecture_overview",
        "description": "返回架构总览：模块列表、declared / observed / matched / drift 计数与 has_drift。只读，不修改任何文件。",
        "inputSchema": {
            "type": "object",
            "properties": {"repo": _COMMON_REPO, "model": _COMMON_MODEL},
            "required": ["repo", "model"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_module_context",
        "description": "返回指定模块的入边、出边、关联的 declared 声明与精确 observed file:line 源码证据。模块不存在时返回明确错误，不会猜测。只读。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": _COMMON_REPO,
                "model": _COMMON_MODEL,
                "module": {
                    "type": "string",
                    "description": "模块名（模型中 link 绑定到一级目录的名称，如 orders）。",
                },
            },
            "required": ["repo", "model", "module"],
            "additionalProperties": False,
        },
    },
    {
        "name": "check_drift",
        "description": "返回完整结构化漂移报告：matched、undeclared_dependency（代码有模型无）、missing_in_code（模型有代码无）、not_reconciled。只读。",
        "inputSchema": {
            "type": "object",
            "properties": {"repo": _COMMON_REPO, "model": _COMMON_MODEL},
            "required": ["repo", "model"],
            "additionalProperties": False,
        },
    },
]


def tools() -> list[dict[str, Any]]:
    """tools/list 返回的工具清单（深拷贝，避免调用方改动全局定义）。"""
    import copy

    return copy.deepcopy(TOOLS)


# ---- 工具实现 ----


def _edge_summary(edge: dict[str, Any]) -> dict[str, Any]:
    """总览 / 模块上下文用的精简边：只保留来源、目标与证据计数。"""
    return {
        "source": edge["source"],
        "target": edge["target"],
        "declared_count": len(edge["declared"]),
        "observed_count": len(edge["observed"]),
    }


def _tool_overview(repo: Path, model: Path) -> dict[str, Any]:
    report = _reconcile(repo, model)
    all_edges = sorted(
        (*report.matched, *report.undeclared_dependency, *report.missing_in_code),
        key=lambda edge: (edge.source, edge.target),
    )
    return {
        "repo": report.repo,
        "model": report.model,
        "modules": list(report.modules),
        "summary": report.summary(),
        "has_drift": report.has_drift,
        "edges": [_edge_summary(edge.to_dict()) for edge in all_edges],
    }


def _tool_module_context(repo: Path, model: Path, module: str) -> dict[str, Any]:
    if not isinstance(module, str) or not module.strip():
        raise ToolError("参数 module 必须是非空字符串")
    report = _reconcile(repo, model)
    if module not in report.modules:
        raise ToolError(f"模块不存在：{module!r}；可用模块：{', '.join(report.modules)}")
    incoming: list[dict[str, Any]] = []
    outgoing: list[dict[str, Any]] = []
    for category, edges in (
        ("matched", report.matched),
        ("undeclared_dependency", report.undeclared_dependency),
        ("missing_in_code", report.missing_in_code),
    ):
        for edge in edges:
            if edge.target == module:
                item = edge.to_dict()
                item["status"] = category
                incoming.append(item)
            if edge.source == module:
                item = edge.to_dict()
                item["status"] = category
                outgoing.append(item)
    return {
        "repo": report.repo,
        "model": report.model,
        "module": module,
        "incoming": incoming,
        "outgoing": outgoing,
    }


def _tool_check_drift(repo: Path, model: Path) -> dict[str, Any]:
    return _reconcile(repo, model).to_dict()


_TOOL_ALLOWED_KEYS = {
    "get_architecture_overview": frozenset({"repo", "model"}),
    "get_module_context": frozenset({"repo", "model", "module"}),
    "check_drift": frozenset({"repo", "model"}),
}

_TOOL_IMPLEMENTATIONS = {
    "get_architecture_overview": lambda repo, model, arguments: _tool_overview(repo, model),
    "get_module_context": lambda repo, model, arguments: _tool_module_context(repo, model, arguments["module"]),
    "check_drift": lambda repo, model, arguments: _tool_check_drift(repo, model),
}


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """执行工具，返回 MCP result 对象；业务错误以 isError 返回。"""
    if name not in _TOOL_IMPLEMENTATIONS:
        return _tool_result({"error": f"未知工具：{name!r}"}, is_error=True)
    unexpected = sorted(set(arguments) - _TOOL_ALLOWED_KEYS[name])
    if unexpected:
        return _tool_result({"error": f"存在未声明的额外参数：{', '.join(unexpected)}"}, is_error=True)
    try:
        repo, model = _repo_and_model(arguments)
        result = _TOOL_IMPLEMENTATIONS[name](repo, model, arguments)
    except ToolError as exc:
        return _tool_result({"error": str(exc)}, is_error=True)
    except KeyError as exc:
        return _tool_result({"error": f"缺少必填参数：{exc.args[0]!r}"}, is_error=True)
    return _tool_result(result)


def _tool_result(payload: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}],
        "structuredContent": payload,
        "isError": is_error,
    }


# ---- 消息分发 ----


def handle_message(request: dict[str, Any]) -> list[dict[str, Any]]:
    """处理一条 JSON-RPC 消息，返回需要写回的响应列表（通知返回空列表）。"""
    if not isinstance(request, dict):
        return [_error(None, _INVALID_REQUEST, "请求必须是 JSON 对象")]
    request_id = request.get("id")
    is_notification = "id" not in request
    if request.get("jsonrpc") != "2.0":
        return [] if is_notification else [_error(request_id, _INVALID_REQUEST, "jsonrpc 必须是 '2.0'")]
    method = request.get("method")
    if not isinstance(method, str):
        return [] if is_notification else [_error(request_id, _INVALID_REQUEST, "缺少 method")]

    if method == "notifications/initialized" or method.startswith("notifications/"):
        return [] if is_notification else [_error(request_id, _INVALID_REQUEST, "带 id 的 notification 不是合法通知")]
    if method == "initialize":
        if is_notification:
            return []
        return [
            {
                "jsonrpc": "2.0",
                "id": request_id,
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                },
            }
        ]
    if method == "ping":
        return [] if is_notification else [{"jsonrpc": "2.0", "id": request_id, "result": {}}]
    if method == "tools/list":
        return [] if is_notification else [{"jsonrpc": "2.0", "id": request_id, "result": {"tools": tools()}}]
    if method == "tools/call":
        params = request.get("params") or {}
        if not isinstance(params, dict):
            return [] if is_notification else [_error(request_id, _INVALID_PARAMS, "params 必须是对象")]
        name = params.get("name")
        if not isinstance(name, str):
            return [] if is_notification else [_error(request_id, _INVALID_PARAMS, "params.name 必须是字符串")]
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return [] if is_notification else [_error(request_id, _INVALID_PARAMS, "params.arguments 必须是对象")]
        try:
            result = _call_tool(name, arguments)
        except Exception as exc:  # noqa: BLE001 - RPC 边界必须保持会话存活
            if is_notification:
                return []
            return [_error(request_id, _INTERNAL_ERROR, f"内部错误：{exc}")]
        return [] if is_notification else [{"jsonrpc": "2.0", "id": request_id, "result": result}]
    if is_notification:
        return []
    return [_error(request_id, _METHOD_NOT_FOUND, f"未知方法：{method!r}")]


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}
