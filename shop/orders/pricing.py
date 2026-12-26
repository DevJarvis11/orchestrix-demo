"""What an order costs. All amounts are whole cents."""

from dataclasses import dataclass

FREE_SHIPPING_FROM = 5000
SHIPPING = 499
TAX_PERCENT = 20
COUPONS = {"WELCOME10": 10, "SPRING25": 25}  # code -> percent off the items


class UnknownCoupon(Exception):
    pass


@dataclass(frozen=True)
class Line:
    sku: str
    unit_cents: int
    quantity: int


@dataclass(frozen=True)
class Price:
    items: int
    discount: int
    shipping: int
    tax: int

    @property
    def total(self) -> int:
        return self.items - self.discount + self.shipping + self.tax


def percent_of(amount: int, percent: int) -> int:
    """Rounded half up, without floats."""
    return (amount * percent + 50) // 100


def price_order(lines: list[Line], coupon: str | None = None) -> Price:
    items = sum(line.unit_cents * line.quantity for line in lines)
    discount = 0
    if coupon is not None:
        if coupon not in COUPONS:
            raise UnknownCoupon(coupon)
        discount = percent_of(items, COUPONS[coupon])
    discounted = items - discount
    shipping = 0 if discounted >= FREE_SHIPPING_FROM else SHIPPING
    tax = percent_of(discounted + shipping, TAX_PERCENT)
    return Price(items=items, discount=discount, shipping=shipping, tax=tax)
