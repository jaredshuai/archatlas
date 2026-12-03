"""``python -m spikes.atlas_mcp`` 入口：stdin/stdout 上的 JSON-RPC 2.0 消息循环。"""
from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from typing import Any

from .server import handle_message


class _TextAsBinary:
    """在测试或宿主传入无 .buffer 的文本 stdin 时，按 UTF-8 转成字节接口。"""

    def __init__(self, text_stream: Any) -> None:
        self._stream = text_stream
        self._buffer = b""

    def readline(self) -> bytes:
        line = self._stream.readline()
        return line.encode("utf-8") if isinstance(line, str) else line

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            chunk = self._stream.read()
            return self._buffer + (chunk.encode("utf-8") if isinstance(chunk, str) else chunk)
        while len(self._buffer) < size:
            chunk = self._stream.read(max(size - len(self._buffer), 1))
            if not chunk:
                break
            self._buffer += chunk.encode("utf-8") if isinstance(chunk, str) else chunk
        result, self._buffer = self._buffer[:size], self._buffer[size:]
        return result


def _read_frames(binary: Any) -> Iterator[bytes]:
    """逐条产出 stdin 里的原始帧字节。

    支持两种分帧，可混用：
    - 按行一条 JSON（MCP 2025-06-18 stdio 标准分帧，任意非 Content-Length 非空行均送交解析）；
    - ``Content-Length: N\\r\\n\\r\\n<body>``（可选兼容模式）。N 是**字节数**，
      所以 body 必须按字节读取再解码；若按字符数读取，含多字节字符的消息会读错位。
    """
    while True:
        line = binary.readline()
        if not line:
            return
        stripped = line.strip()
        if not stripped:
            continue  # 帧之间的空行
        if stripped.lower().startswith(b"content-length:"):
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                continue
            if length < 0:
                continue
            while True:  # 跳到头部结束的空行
                blank = binary.readline()
                if not blank or not blank.strip():
                    break
            yield binary.read(length)  # 按字节读，与 Content-Length 口径一致
            continue
        yield stripped


def _write_message(stream: Any, message: dict[str, Any]) -> None:
    stream.write(json.dumps(message, ensure_ascii=False) + "\n")
    stream.flush()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    # 入站按字节处理：Content-Length 是字节数，不能经过按字符计数的文本层
    binary = sys.stdin.buffer if hasattr(sys.stdin, "buffer") else _TextAsBinary(sys.stdin)
    for raw_frame in _read_frames(binary):
        try:
            text = raw_frame.decode("utf-8").strip()
        except UnicodeDecodeError as exc:
            _write_message(
                sys.stdout,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
            )
            continue
        if not text:
            continue
        try:
            request = json.loads(text)
        except json.JSONDecodeError as exc:
            _write_message(
                sys.stdout,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
            )
            continue
        for response in handle_message(request):
            _write_message(sys.stdout, response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
