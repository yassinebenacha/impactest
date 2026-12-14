from shop.cart import Cart


def test_cart_total_with_discount():
    cart = Cart()
    cart.add(60)
    cart.add(40)
    assert cart.total(discount_percent=10) == 90
