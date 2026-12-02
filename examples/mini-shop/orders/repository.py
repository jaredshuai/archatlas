"""订单仓储：示例中用内存字典代替数据库。"""
from dataclasses import replace

from shared.models import Order, OrderStatus


class OrderRepository:
    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}

    def save(self, order: Order) -> None:
        self._orders[order.order_id] = order

    def get(self, order_id: str) -> Order:
        try:
            return self._orders[order_id]
        except KeyError:
            raise LookupError(f"order not found: {order_id}") from None

    def update_status(self, order_id: str, status: OrderStatus) -> Order:
        updated = replace(self.get(order_id), status=status)
        self.save(updated)
        return updated
