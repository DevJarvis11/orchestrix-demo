"""Settings from the environment. There are no defaults for secrets."""

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    database: str
    service_token: str
    token_secret: str
    catalog_url: str
    payments_url: str
    request_timeout: float


def load() -> Settings:
    return Settings(
        database=os.environ.get("SHOP_DATABASE", "shop.db"),
        service_token=os.environ["SHOP_SERVICE_TOKEN"],
        token_secret=os.environ["SHOP_TOKEN_SECRET"],
        catalog_url=os.environ.get("SHOP_CATALOG_URL", "http://catalog:8000"),
        payments_url=os.environ.get("SHOP_PAYMENTS_URL", "http://payments:8000"),
        request_timeout=float(os.environ.get("SHOP_REQUEST_TIMEOUT", "5")),
    )
