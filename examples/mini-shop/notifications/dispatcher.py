"""通知分发：按事件类型选择渠道。"""
from shared import events

from .channels import OPS_MAILBOX, EmailChannel, SmsChannel


class NotificationDispatcher:
    def __init__(self) -> None:
        self._email = EmailChannel()
        self._sms = SmsChannel()

    def dispatch(self, event: events.DomainEvent) -> None:
        handler = {
            events.OrderPlaced: self._on_order_placed,
            events.OrderCancelled: self._on_order_cancelled,
            events.LowStockDetected: self._on_low_stock,
        }[type(event)]
        handler(event)

    def _on_order_placed(self, event: events.OrderPlaced) -> None:
        self._email.send(event.customer_id, "Order placed", f"order {event.order_id}, total {event.total}")

    def _on_order_cancelled(self, event: events.OrderCancelled) -> None:
        self._email.send(event.customer_id, "Order cancelled", f"order {event.order_id}")

    def _on_low_stock(self, event: events.LowStockDetected) -> None:
        self._sms.send(OPS_MAILBOX, "Low stock", f"{event.sku}: only {event.available} left")
