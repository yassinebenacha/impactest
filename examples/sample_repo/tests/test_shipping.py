from shop.shipping import shipping_cost


def test_shipping_cost():
    assert shipping_cost(1) == 5.0
    assert shipping_cost(3) == 9.0
