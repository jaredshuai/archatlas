"""订单应用服务：编排库存预占、支付扣款与订单通知。"""
import shared.ids
from inventory.reservation import StockReservation
from payments.gateway import PaymentGateway
from shared.events import OrderCancelled, OrderPlaced
from shared.models import Money, Order, OrderStatus

from .repository import OrderRepository


class PlaceOrderService:
    """下单与取消的用例编排。"""

    def __init__(self, orders: OrderRepository, inventory: StockReservation, payments: PaymentGateway) -> None:
        self._orders = orders
        self._inventory = inventory
        self._payments = payments

    def place_order(self, customer_id: str, sku: str, quantity: int, amount: Money) -> str:
        """下单：先预占库存，再扣款，最后通知顾客。"""
        order_id = shared.ids.new_id("ord")
        self._inventory.reserve(order_id, sku, quantity)
        self._payments.charge(order_id, amount)
        order = Order(order_id, customer_id, sku, quantity, amount, OrderStatus.PAID)
        self._orders.save(order)
        self._notify(OrderPlaced(order_id, customer_id, amount))
        return order_id

    def cancel_order(self, order_id: str) -> None:
        """取消订单：释放库存、退款，并通知顾客。"""
        order = self._orders.get(order_id)
        if order.status is OrderStatus.CANCELLED:
            return
        self._inventory.release(order_id)
        self._payments.refund(order_id)
        self._orders.update_status(order_id, OrderStatus.CANCELLED)
        self._notify(OrderCancelled(order_id, order.customer_id))

    def _notify(self, event: OrderPlaced | OrderCancelled) -> None:
        # 延迟导入：通知不是下单主流程的硬依赖，不应在模块加载期绑定
        from notifications.dispatcher import NotificationDispatcher

        NotificationDispatcher().dispatch(event)
