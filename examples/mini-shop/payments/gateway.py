"""支付网关：封装对外部支付渠道的扣款与退款（示例中只记录在内存里）。"""
from shared.models import Money


class PaymentGateway:
    def __init__(self) -> None:
        self._charges: dict[str, Money] = {}

    def charge(self, order_id: str, amount: Money) -> str:
        """扣款并返回渠道流水号。"""
        self._charges[order_id] = amount
        return f"ch-{order_id}"

    def refund(self, order_id: str) -> Money | None:
        """全额退款；没有扣款记录时返回 None。"""
        return self._charges.pop(order_id, None)

    def charges(self) -> dict[str, Money]:
        return dict(self._charges)
