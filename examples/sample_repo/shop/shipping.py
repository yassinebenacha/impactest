"""Shipping costs. Independent of pricing, so its tests are not impacted by it."""


def shipping_cost(weight_kg: float) -> float:
    return 5.0 if weight_kg <= 1 else 5.0 + 2.0 * (weight_kg - 1)
