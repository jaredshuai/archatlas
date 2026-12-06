"""扫描 LikeC4 的 stdout / stderr，抓住退出码为 0 的假绿。

LikeC4 1.61.1 对嵌套 actor 会打印 ``Sequence view does not support nested actors``，
``--json`` 仍给出 ``valid: true``，进程退出码也是 0。只看退出码或只看 JSON 都会放行。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("nested-actor", re.compile(r"Sequence view does not support nested actors", re.IGNORECASE)),
    ("invalid-parent-child", re.compile(r"Invalid parent-child relationship", re.IGNORECASE)),
    ("invalid-reference", re.compile(r"Invalid reference", re.IGNORECASE)),
    ("unresolved", re.compile(r"Could not resolve", re.IGNORECASE)),
    ("invalid", re.compile(r"\bInvalid\b")),
    ("error", re.compile(r"\berror\b", re.IGNORECASE)),
)


@dataclass(frozen=True)
class StreamHit:
    """一条命中的诊断。``line`` 是截断后的原文，避免把整段打包日志塞进报告。"""

    pattern: str
    stream: str
    line: str

    def to_dict(self) -> dict[str, str]:
        """序列化成门禁报告里的一条 hit。"""
        return {"pattern": self.pattern, "stream": self.stream, "line": self.line}


@dataclass(frozen=True)
class FalseGreenReport:
    """一次 validate / build 的门禁结论。``ok`` 要求退出码为 0、文本无诊断、JSON 也无错误。"""

    exit_code: int
    hits: tuple[StreamHit, ...]
    json_valid: bool | None
    total_errors: int | None

    @property
    def ok(self) -> bool:
        """退出码、文本诊断和 JSON 计数三者都干净才算通过。"""
        json_failed = self.json_valid is False or (self.total_errors or 0) > 0
        return self.exit_code == 0 and not self.hits and not json_failed

    def to_dict(self) -> dict[str, Any]:
        """序列化成可打印的结构化诊断。"""
        return {
            "ok": self.ok,
            "exitCode": self.exit_code,
            "hits": [hit.to_dict() for hit in self.hits],
            "jsonValid": self.json_valid,
            "totalErrors": self.total_errors,
        }


def scan_likec4_streams(stdout: str, stderr: str, exit_code: int) -> FalseGreenReport:
    """同时检查两个流和退出码。JSON 块先摘掉，避免 ``"errors": []`` 被当成错误。"""
    stdout_text, stdout_json = _strip_json_objects(stdout)
    stderr_text, stderr_json = _strip_json_objects(stderr)
    hits = (*_match_stream("stdout", stdout_text), *_match_stream("stderr", stderr_text))
    json_valid, total_errors = _json_status([*stdout_json, *stderr_json])
    return FalseGreenReport(exit_code, hits, json_valid, total_errors)


def _match_stream(stream: str, text: str) -> tuple[StreamHit, ...]:
    """在一个流里按行匹配已知诊断。同一行可以命中多条模式，总数封顶。"""
    hits: list[StreamHit] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for name, pattern in _PATTERNS:
            if pattern.search(line):
                hits.append(StreamHit(name, stream, line[:240]))
                if len(hits) >= 20:
                    return tuple(hits)
    return tuple(hits)


def _strip_json_objects(text: str) -> tuple[str, list[dict[str, Any]]]:
    """摘出文本里的 JSON 对象，返回剩余文本和对象列表。"""
    decoder = json.JSONDecoder()
    objects: list[dict[str, Any]] = []
    pieces: list[str] = []
    index = 0
    while index < len(text):
        start = text.find("{", index)
        if start < 0:
            pieces.append(text[index:])
            break
        try:
            value, end = decoder.raw_decode(text, start)
        except json.JSONDecodeError:
            pieces.append(text[index : start + 1])
            index = start + 1
            continue
        pieces.append(text[index:start])
        if isinstance(value, dict):
            objects.append(value)
        index = end
    return "".join(pieces), objects


def _json_status(objects: list[dict[str, Any]]) -> tuple[bool | None, int | None]:
    """读取 ``valid`` / ``totalErrors`` / 非空 ``errors``。嵌套在 ``stats`` 里的计数也算。"""
    saw = False
    valid = True
    total = 0
    for root in objects:
        for obj in _walk_dicts(root):
            if isinstance(obj.get("valid"), bool):
                saw = True
                if obj["valid"] is False:
                    valid = False
            if isinstance(obj.get("totalErrors"), int):
                saw = True
                total = max(total, obj["totalErrors"])
            errors = obj.get("errors")
            if isinstance(errors, list):
                saw = True
                if errors:
                    valid = False
                    total = max(total, len(errors))
    if not saw:
        return None, None
    return valid, total


def _walk_dicts(value: Any) -> Any:
    """深度优先产出嵌套字典。"""
    if isinstance(value, dict):
        yield value
        for item in value.values():
            yield from _walk_dicts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_dicts(item)
