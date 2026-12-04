"""Opt-in, intentionally unsuccessful cases for the local Scryr Health demo."""

import pytest


@pytest.mark.parametrize(
    ("actual", "expected"),
    [(4, 6), (1590, 1790)],
    ids=["inventory-mismatch", "checkout-total-mismatch"],
)
def test_demo_assertion_failure(actual: int, expected: int) -> None:
    assert actual == expected


@pytest.fixture(
    params=["catalog database", "payment gateway"], ids=["catalog", "payments"]
)
def demo_dependency(request: pytest.FixtureRequest) -> str:
    raise RuntimeError(f"Demo setup failed: {request.param} is unavailable")


def test_demo_setup_error(demo_dependency: str) -> None:
    assert demo_dependency


@pytest.mark.parametrize("feature", ["guest checkout", "bulk discounts"])
def test_demo_skipped_feature(feature: str) -> None:
    pytest.skip(f"Demo feature disabled: {feature}")
