"""Start one service: `python -m shop.main catalog` (or `orders`, `payments`)."""

import os
import socket
import sys

import httpx
import uvicorn
from fastapi import FastAPI
from prometheus_client import start_http_server

from shop.catalog.app import create_app as catalog_app
from shop.catalog.store import CatalogStore
from shop.common import faults, telemetry
from shop.common.auth import Auth
from shop.common.settings import load
from shop.orders.app import create_app as orders_app
from shop.orders.clients import CatalogClient, PaymentsClient
from shop.orders.store import OrderStore
from shop.payments.app import create_app as payments_app
from shop.payments.ledger import Ledger
from shop.payments.processor import Processor


def build(service: str) -> FastAPI:
    s = load()
    switches = faults.from_env()
    database = telemetry.MeasuredDatabase(s.database, switches)
    auth = Auth(s.service_token, s.token_secret)

    def client(target: str, url: str) -> httpx.Client:
        return httpx.Client(
            base_url=url,
            timeout=s.request_timeout,
            transport=telemetry.Outgoing(target, switches),
        )

    if service == "catalog":
        app = catalog_app(CatalogStore(database), auth)
    elif service == "payments":
        app = payments_app(Ledger(database), auth, Processor(switches))
    elif service == "orders":
        app = orders_app(
            OrderStore(database),
            CatalogClient(client("catalog", s.catalog_url), s.service_token),
            PaymentsClient(client("payments", s.payments_url), s.service_token),
            auth,
        )
    else:
        raise SystemExit(f"no such service: {service}")
    app.add_middleware(telemetry.Requests, faults=switches)
    faults.in_background(switches, s.database)
    return app


def main() -> None:
    service = sys.argv[1]
    telemetry.start(service)
    app = build(service)
    if port := os.environ.get("SHOP_METRICS_PORT"):
        start_http_server(int(port), addr="127.0.0.1")
    # Several instances of a service share its port; the kernel spreads the connections.
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    listener.bind((os.environ.get("SHOP_HOST", "127.0.0.1"), int(os.environ.get("SHOP_PORT", "8000"))))
    config = uvicorn.Config(app, log_config=None, access_log=False)
    uvicorn.Server(config).run(sockets=[listener])


if __name__ == "__main__":
    main()
