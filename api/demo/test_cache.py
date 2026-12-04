"""Opt-in cache health examples using a local stub, never a live Redis server."""

from types import SimpleNamespace

import pytest
from northwind_api import main


@pytest.mark.parametrize("available, expected", [(True, "ok"), (False, "unavailable")])
def test_cache_health(
    available: bool, expected: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_database(*args: object, **kwargs: object) -> None:
        raise OSError("Database intentionally disconnected in cache demo")

    monkeypatch.setattr(main.psycopg, "connect", no_database)
    monkeypatch.setattr(
        main.redis,
        "from_url",
        lambda *args, **kwargs: SimpleNamespace(ping=lambda: available),
    )
    assert main.health()["redis"] == expected
    print(f"Stub Redis ping: {available}.\nHealth result: {expected}.")


def test_cache_cluster_failover() -> None:
    pytest.skip(
        "Demo: Redis cluster is not configured. Failover requires a multi-node test fixture."
    )


@pytest.fixture
def unavailable_cache() -> None:
    raise ConnectionError(
        "Demo setup error: cache fixture connection refused. No live Redis request was made."
    )


def test_cache_session_restore(unavailable_cache: None) -> None:
    assert unavailable_cache is not None
