"""A shopping cart that depends on shop.pricing."""
from shop.pricing import apply_discount


class Cart:
    def __init__(self) -> None:
        self.items: list[float] = []

    def add(self, price: float) -> None:
        self.items.append(price)

    def total(self, discount_percent: float = 0) -> float:
        return apply_discount(sum(self.items), discount_percent)
