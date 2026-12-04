"""Opt-in payment examples; all successful payments use the local Stripe stub."""

import pytest
from northwind_api.stripe_client import create_payment_intent


@pytest.mark.parametrize("amount", [100, 2500, 50000])
def test_stub_payment_intent(amount: int) -> None:
    intent = create_payment_intent(
        stripe_secret_key="sk_test_stub",
        amount_cents=amount,
        currency="usd",
        metadata={"demo": "true"},
    )
    assert intent["status"] == "stubbed"
    assert intent["payment_intent_id"].startswith("pi_stub_")
    print(
        f"Payment amount: {amount} cents.\nLocal stub created the intent; no charge was made."
    )


def test_payment_refunds() -> None:
    pytest.skip(
        "Demo: refunds are not implemented by the local payment stub. No Stripe credentials are used."
    )


@pytest.fixture
def unavailable_gateway() -> None:
    raise ConnectionError(
        "Demo setup error: payment gateway fixture timed out. No Stripe API request was made."
    )


def test_gateway_reconciliation(unavailable_gateway: None) -> None:
    assert unavailable_gateway is not None
