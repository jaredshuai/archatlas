"""``python -m spikes.atlas_mcp`` 入口：stdin/stdout 上的 JSON-RPC 2.0 消息循环。"""
from __future__ import annotations

import json
import sys
from typing import Any

from .server import handle_message


def _read_frames(binary: Any) -> Any:
    """逐条产出 stdin 里的 JSON 文本（已解码）。

    支持两种分帧，可混用：
    - ``Content-Length: N\\r\\n\\r\\n<body>``（MCP stdio 规范写法）。N 是**字节数**，
      所以 body 必须按字节读取再解码；若按字符数读取，含多字节字符的消息会读错位。
    - 按行一条 JSON（便于手工调试与测试）。
    """
    while True:
        line = binary.readline()
        if not line:
            return
        stripped = line.strip()
        if not stripped:
            continue  # 帧之间的空行
        if stripped[:1] == b"{":
            yield stripped.decode("utf-8")  # 按行 JSON：整行就是一条消息
            continue
        if stripped.lower().startswith(b"content-length:"):
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                continue
            while True:  # 跳到头部结束的空行
                blank = binary.readline()
                if not blank or not blank.strip():
                    break
            body = binary.read(length)  # 按字节读，与 Content-Length 口径一致
            yield body.decode("utf-8")


def _write_message(stream: Any, message: dict[str, Any]) -> None:
    stream.write(json.dumps(message, ensure_ascii=False) + "\n")
    stream.flush()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    # 入站按字节处理：Content-Length 是字节数，不能经过按字符计数的文本层
    binary = sys.stdin.buffer if hasattr(sys.stdin, "buffer") else sys.stdin
    for text in _read_frames(binary):
        text = text.strip()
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
