"""库存预占：为订单锁定或释放库存，库存不足时抛出领域异常。"""
from notifications.dispatcher import NotificationDispatcher
from shared.events import LowStockDetected, StockReserved

from .stock import StockBook


class OutOfStock(Exception):
    pass


class StockReservation:
    def __init__(self, book: StockBook) -> None:
        self._book = book
        self._reservations: dict[str, StockReserved] = {}

    def reserve(self, order_id: str, sku: str, quantity: int) -> StockReserved:
        level = self._book.get_or_create(sku)
        if level.available < quantity:
            raise OutOfStock(f"{sku}: available {level.available}, requested {quantity}")
        level.reserved += quantity
        reservation = StockReserved(order_id, sku, quantity)
        self._reservations[order_id] = reservation
        self._alert_if_low(sku)
        return reservation

    def release(self, order_id: str) -> None:
        reservation = self._reservations.pop(order_id, None)
        if reservation is not None:
            self._book.get_or_create(reservation.sku).reserved -= reservation.quantity

    def _alert_if_low(self, sku: str) -> None:
        level = self._book.get_or_create(sku)
        if self._book.is_low(sku):
            NotificationDispatcher().dispatch(LowStockDetected(sku, level.available))
