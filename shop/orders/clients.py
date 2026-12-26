"""How the order service talks to the catalog and to payments."""

import httpx

from shop.common.retry import with_retries


class OutOfStock(Exception):
    pass


class UnknownProduct(Exception):
    pass


class PaymentDeclined(Exception):
    pass


class CatalogClient:
    def __init__(self, http: httpx.Client, service_token: str) -> None:
        self._http = http
        self._headers = {"X-Service-Token": service_token}

    def price_cents(self, sku: str) -> int:
        response = with_retries(lambda: self._http.get(f"/products/{sku}"))
        if response.status_code == 404:
            raise UnknownProduct(sku)
        return response.raise_for_status().json()["price_cents"]

    def reserve(self, order_id: str, items: dict[str, int]) -> None:
        """Safe to repeat: the catalog reserves once per order."""
        response = with_retries(
            lambda: self._http.put(
                f"/reservations/{order_id}", json={"items": items}, headers=self._headers
            )
        )
        if response.status_code == 409:
            raise OutOfStock(response.json()["detail"])
        response.raise_for_status()

    def release(self, order_id: str) -> None:
        with_retries(
            lambda: self._http.delete(f"/reservations/{order_id}", headers=self._headers)
        ).raise_for_status()


class PaymentsClient:
    def __init__(self, http: httpx.Client, service_token: str) -> None:
        self._http = http
        self._headers = {"X-Service-Token": service_token}

    def charge(self, order_id: str, amount_cents: int, card_token: str) -> None:
        """Safe to repeat: the order id is the idempotency key."""
        response = with_retries(
            lambda: self._http.post(
                "/charges",
                json={"amount_cents": amount_cents, "card_token": card_token},
                headers={**self._headers, "Idempotency-Key": order_id},
            )
        )
        if response.status_code == 402:
            raise PaymentDeclined(response.json()["detail"])
        response.raise_for_status()

    def refund(self, order_id: str, amount_cents: int) -> None:
        with_retries(
            lambda: self._http.post(
                "/refunds",
                json={"charge_key": order_id, "amount_cents": amount_cents},
                headers={**self._headers, "Idempotency-Key": f"refund-{order_id}"},
            )
        ).raise_for_status()
