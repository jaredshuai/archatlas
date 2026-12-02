"""订单入口：把外部请求翻译成对应用服务的调用（示例省略 HTTP 框架）。"""
from shared.models import Money

from .service import PlaceOrderService


class OrderApi:
    def __init__(self, service: PlaceOrderService) -> None:
        self._service = service

    def place_order(self, customer_id: str, sku: str, quantity: int, unit_price_cents: int) -> str:
        """下单并返回订单号；金额按单价 × 数量计算。"""
        amount = Money(unit_price_cents * quantity)
        return self._service.place_order(customer_id, sku, quantity, amount)

    def cancel_order(self, order_id: str) -> None:
        self._service.cancel_order(order_id)
