"""库存水位：记录每个 SKU 的在手数量与预占数量。"""
from dataclasses import dataclass

import shared.ids


@dataclass
class StockLevel:
    sku: str
    on_hand: int
    reserved: int = 0

    @property
    def available(self) -> int:
        return self.on_hand - self.reserved


class StockBook:
    """库存账本：示例中用内存字典代替数据库。"""

    LOW_STOCK_THRESHOLD = 3

    def __init__(self) -> None:
        self._levels: dict[str, StockLevel] = {}

    def get_or_create(self, sku: str, on_hand: int = 0) -> StockLevel:
        if sku not in self._levels:
            self._levels[sku] = StockLevel(sku, on_hand)
        return self._levels[sku]

    def restock(self, sku: str, quantity: int) -> str:
        """补货并返回调整单号。"""
        level = self.get_or_create(sku)
        level.on_hand += quantity
        return shared.ids.new_id("adj")

    def is_low(self, sku: str) -> bool:
        return self.get_or_create(sku).available <= self.LOW_STOCK_THRESHOLD
