"""通知渠道：示例中不接真实服务商，只把消息写进日志。"""
from shared.logging import get_logger

OPS_MAILBOX = "ops@example.com"


class _LoggingChannel:
    """把消息写进日志的渠道基类。"""

    name: str

    def send(self, recipient: str, subject: str, body: str) -> None:
        get_logger(self.name).info("[%s] to=%s subject=%s body=%s", self.name, recipient, subject, body)


class EmailChannel(_LoggingChannel):
    name = "email"


class SmsChannel(_LoggingChannel):
    name = "sms"
