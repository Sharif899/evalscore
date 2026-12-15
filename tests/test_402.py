"""Regression tests for the evalscore paywall.

These test the unpaid path only: an unpaid POST must return 402
with the exact price and seller address. The paid path is proven by
the live end-to-end buyer runs (see README), not mocked here.
"""

import base64
import json

from fastapi.testclient import TestClient

from app.config import DEVNET_USDC_MINT, settings
from app.main import app

client = TestClient(app)

BODY = {
    "response": "The Eiffel Tower is in Paris.",
    "context": "The Eiffel Tower is in Paris, France.",
}


def test_health_is_free() -> None:
    reply = client.get("/health")
    assert reply.status_code == 200
    assert reply.json()["service"] == "evalscore"


def test_unpaid_evaluate_returns_402_with_price_and_seller() -> None:
    reply = client.post("/evaluate", json=BODY)
    assert reply.status_code == 402
    header = reply.headers.get("payment-required")
    assert header, "402 must carry a payment-required header"
    required = json.loads(base64.urlsafe_b64decode(header + "=="))
    assert required["x402Version"] == 2
    accepts = required["accepts"]
    assert len(accepts) == 1
    option = accepts[0]
    assert option["scheme"] == "exact"
    assert option["network"] == "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
    assert option["asset"] == DEVNET_USDC_MINT
    assert option["amount"] == "10000"  # $0.01 in 6-decimal USDC
    assert option["payTo"] == settings.pay_to


def test_unpaid_topup_returns_402_with_price_and_seller() -> None:
    reply = client.post(
        "/topup", json={"owner": "7BwN4styqm4WZCqmps4UaVPGxqeEpFjCYHyfU9acJxVm"}
    )
    assert reply.status_code == 402
    header = reply.headers.get("payment-required")
    assert header, "402 must carry a payment-required header"
    required = json.loads(base64.urlsafe_b64decode(header + "=="))
    assert required["x402Version"] == 2
    accepts = required["accepts"]
    assert len(accepts) == 1
    option = accepts[0]
    assert option["scheme"] == "exact"
    assert option["network"] == "solana:EtWTRABZaYq6iMfeYKouRu166VU2xqa1"
    assert option["asset"] == DEVNET_USDC_MINT
    assert option["amount"] == "100000"  # $0.10 in 6-decimal USDC
    assert option["payTo"] == settings.pay_to
