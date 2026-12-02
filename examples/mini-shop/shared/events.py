"""跨模块共享的领域事件（纯数据，不含行为）。"""
from dataclasses import dataclass

from .models import Money


@dataclass(frozen=True)
class OrderPlaced:
    order_id: str
    customer_id: str
    total: Money


@dataclass(frozen=True)
class OrderCancelled:
    order_id: str
    customer_id: str


@dataclass(frozen=True)
class StockReserved:
    order_id: str
    sku: str
    quantity: int


@dataclass(frozen=True)
class LowStockDetected:
    sku: str
    available: int


# 所有可能被分发的领域事件
DomainEvent = OrderPlaced | OrderCancelled | LowStockDetected
