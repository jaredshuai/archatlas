"""ID 生成工具。"""
import uuid


def new_id(prefix: str) -> str:
    """返回带业务前缀的短 ID，例如 ``ord-1a2b3c4d``。"""
    return f"{prefix}-{uuid.uuid4().hex[:8]}"
