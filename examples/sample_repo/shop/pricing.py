"""Price helpers."""


def apply_discount(price: float, percent: float) -> float:
    """Return `price` reduced by `percent` percent."""
    return price * (1 - percent / 100)
