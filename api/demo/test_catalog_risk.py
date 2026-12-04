"""Opt-in catalog and risk result examples; errors and skips are intentional."""

import pytest
from northwind_api.catalog import get_product
from northwind_api.risk import score_checkout


@pytest.mark.parametrize("product_id", ["chai-001", "ikura-002"])
def test_catalog_product_is_available(product_id: str) -> None:
    product = get_product(product_id)
    assert product is not None
    assert product.inventory > 0
    print(
        f"Catalog product {product_id} is available.\nInventory: {product.inventory} units."
    )


@pytest.mark.parametrize("total, expected", [(100_000, 12), (250_001, 64)])
def test_standard_order_risk(total: int, expected: int) -> None:
    score = score_checkout(
        order_total_cents=total,
        total_quantity=1,
        shipping_speed="standard",
        products=[],
    )
    assert score == expected
    print(f"Order total: {total} cents.\nRisk score: {score}, as expected.")


def test_regional_catalog() -> None:
    pytest.skip(
        "Demo: regional catalog is disabled. Enable the regional-pricing fixture to run this case."
    )


@pytest.fixture
def unavailable_risk_feed() -> None:
    raise RuntimeError(
        "Demo setup error: risk feed is unavailable. No external service was contacted."
    )


def test_live_risk_feed(unavailable_risk_feed: None) -> None:
    assert unavailable_risk_feed is not None
