"""对账：比对支付网关的扣款记录与订单侧应收金额。"""
from collections.abc import Mapping

from shared.models import Money

from .gateway import PaymentGateway


class Reconciler:
    def __init__(self, gateway: PaymentGateway) -> None:
        self._gateway = gateway

    def find_mismatches(self, expected: Mapping[str, Money]) -> dict[str, str]:
        """返回扣款缺失或金额、币种不一致的订单及其原因。"""
        charges = self._gateway.charges()
        reasons = {}
        for order_id, amount in expected.items():
            actual = charges.get(order_id)
            if actual is None:
                reasons[order_id] = "missing charge"
            elif (actual.amount_cents, actual.currency) != (amount.amount_cents, amount.currency):
                reasons[order_id] = f"expected {amount}, got {actual}"
        return reasons
