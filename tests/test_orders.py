"""Orders from start to finish, through HTTP."""

from tests.conftest import Shop


def test_a_paid_order_takes_stock_and_money(shop: Shop) -> None:
    response = shop.buy({"mug": 2})
    assert response.status_code == 201
    order = response.json()
    # 2400 for the mugs, 499 shipping, 20% tax on both
    assert (order["status"], order["total_cents"]) == ("paid", 3479)
    assert shop.products.get("mug").stock == 3
    assert shop.ledger.balance(order["id"]) == 3479


def test_a_declined_card_gives_the_stock_back(shop: Shop) -> None:
    assert shop.buy({"mug": 2}, card_token="bad-card").status_code == 402
    assert shop.products.get("mug").stock == 5


def test_out_of_stock_takes_nothing(shop: Shop) -> None:
    assert shop.buy({"pen": 1, "mug": 6}).status_code == 409
    assert (shop.products.get("pen").stock, shop.products.get("mug").stock) == (100, 5)


def test_unknown_products_and_coupons_are_refused(shop: Shop) -> None:
    assert shop.buy({"hat": 1}).status_code == 422
    assert shop.buy({"mug": 1}, coupon="FREE").status_code == 422


def test_customers_only_see_their_own_orders(shop: Shop) -> None:
    order_id = shop.buy({"pen": 1}, "ann").json()["id"]
    path = f"/orders/{order_id}"
    assert shop.orders.get(path, headers=shop.sign_in("ann")).status_code == 200
    assert shop.orders.get(path, headers=shop.sign_in("bob")).status_code == 404
    assert shop.orders.post(f"{path}/refund", headers=shop.sign_in("bob")).status_code == 404
    assert shop.orders.get(path).status_code == 401
    assert shop.orders.get("/orders", headers=shop.sign_in("bob")).json() == []


def test_a_refund_happens_once(shop: Shop) -> None:
    order_id = shop.buy({"mug": 1}).json()["id"]
    refund = f"/orders/{order_id}/refund"
    assert shop.orders.post(refund, headers=shop.sign_in()).json()["status"] == "refunded"
    assert shop.ledger.balance(order_id) == 0
    assert shop.orders.post(refund, headers=shop.sign_in()).status_code == 409


def test_part_of_an_order_can_be_refunded(shop: Shop) -> None:
    order = shop.buy({"mug": 1}).json()
    path = f"/orders/{order['id']}/refund"
    response = shop.orders.post(path, json={"amount_cents": 500}, headers=shop.sign_in())
    assert response.json()["status"] == "paid"
    assert shop.ledger.balance(order["id"]) == order["total_cents"] - 500
