# Orchestrix demo shop

A small web shop made of three services. It exists so that the
Orchestrix agents have something real to review, investigate and repair.

| Service | Folder | Does |
|---|---|---|
| Catalog | `shop/catalog` | Products and stock |
| Orders | `shop/orders` | Prices an order, reserves stock, takes payment |
| Payments | `shop/payments` | Charges and refunds, with a ledger |

Money is always a whole number of cents. Services call each other over HTTP and
sign in with a shared service token; customers sign in with a customer token.

## Run it

Each service is one process: `python -m shop.main catalog` (or `orders`, `payments`). It serves
Prometheus metrics on `SHOP_METRICS_PORT` and writes OpenTelemetry spans and logs as JSON lines.
`shop/common/faults.py` lists the switches for drills, such as a full disk or a slow network.

## Run the tests

    pip install -r requirements.txt
    python -m pytest
