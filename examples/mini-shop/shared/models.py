"""共享值对象与订单读模型。"""
from dataclasses import dataclass
from enum import Enum


class OrderStatus(Enum):
    """订单状态。"""

    PLACED = "placed"
    PAID = "paid"
    CANCELLED = "cancelled"


@dataclass(frozen=True)
class Money:
    """金额，以最小货币单位（分）表示，避免浮点误差。"""

    amount_cents: int
    currency: str = "USD"

    def __str__(self) -> str:
        return f"{self.amount_cents / 100:.2f} {self.currency}"


@dataclass(frozen=True)
class Order:
    """订单读模型：跨模块共享的订单快照。"""

    order_id: str
    customer_id: str
    sku: str
    quantity: int
    amount: Money
    status: OrderStatus
