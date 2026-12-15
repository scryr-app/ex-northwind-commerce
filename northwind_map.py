"""Monitoring queries for the Northwind Commerce sample."""

from scryr import CredentialRef, MetricQuery, PostHogSource, UpperLimit

_LOCAL_LABEL = 'deployment_environment_name="local"'


def storefront_analytics() -> PostHogSource:
    """Build PostHog queries for the storefront checkout funnel."""
    events = {
        "catalogViews": ("catalog_viewed", "Catalog views"),
        "cartUpdates": ("cart_updated", "Cart updates"),
        "checkoutStarts": ("checkout_started", "Checkout starts"),
        "paymentIntents": ("checkout_intent_created", "Stripe payment intents"),
        "stubbedIntents": ("checkout_intent_created", "Stubbed checkout intents"),
        "checkoutFailures": ("checkout_failed", "Checkout failures"),
    }
    # Event names come from the fixed table above.
    queries = {
        key: (
            "SELECT count() FROM events WHERE event = '" + event + "' "
            "AND timestamp >= toDateTime({start}) AND timestamp < toDateTime({end}) "
            "AND properties.environment = {environment}"
            + (
                " AND properties.payment_mode = 'stripe'"
                if key == "paymentIntents"
                else ""
            )
            + (
                " AND properties.payment_mode = 'stubbed'"
                if key == "stubbedIntents"
                else ""
            )
        )
        for key, (event, _label) in events.items()
    }
    return PostHogSource(
        credentials=CredentialRef(identifier="northwind-posthog-read"),
        project_id=598963,
        query_endpoint="https://us.posthog.com",
        dashboard_url="https://us.posthog.com/project/598963/dashboard/2074658",
        environment="production",
        refresh="on_diagram_load",
        window=86400,
        cache_ttl=60,
        ingestion_delay=120,
        queries=queries,
        titles={key: label for key, (_event, label) in events.items()},
        units=dict.fromkeys(events, "events"),
    )


def catalog_queries() -> list[MetricQuery]:
    """Measure catalog latency, traffic, and error rates."""
    catalog_labels = f'job="northwind-api",{_LOCAL_LABEL},route="/catalog"'
    catalog_requests = "northwind_http_requests_total"
    catalog_duration = "northwind_http_request_duration_seconds"
    catalog_rate = f"sum(rate({catalog_requests}{{{catalog_labels}}}[5m]))"

    def catalog_error_percentage(status_class: int) -> str:
        errors = f'sum(rate({catalog_requests}{{{catalog_labels},status_code=~"{status_class}.."}}[5m]))'
        return f"100 * ({errors} or (0 * {catalog_rate})) / ({catalog_rate} > 0)"

    return [
        *[
            MetricQuery(
                identifier=f"p{round(quantile * 100)} latency",
                expression=(
                    f"histogram_quantile({quantile}, sum by (le) (rate("
                    f"{catalog_duration}_bucket{{{catalog_labels}}}[5m])))"
                ),
                unit="s",
                threshold=UpperLimit(value=0.5) if quantile == 0.95 else None,
            )
            for quantile in (0.5, 0.95, 0.99)
        ],
        MetricQuery(
            identifier="request rate",
            expression=catalog_rate,
            unit="{request}/s",
        ),
        MetricQuery(
            identifier="observed requests",
            expression=f"sum({catalog_requests}{{{catalog_labels}}})",
            unit="{request}",
        ),
        MetricQuery(
            identifier="HTTP 4xx",
            expression=catalog_error_percentage(4),
            unit="%",
        ),
        MetricQuery(
            identifier="HTTP 5xx",
            expression=catalog_error_percentage(5),
            unit="%",
            threshold=UpperLimit(value=1.0),
        ),
    ]


def postgres_queries() -> list[MetricQuery]:
    """Measure Northwind database size and activity."""
    postgres_labels = f'{_LOCAL_LABEL},postgresql_database_name="northwind"'
    return [
        MetricQuery(
            identifier="database size",
            expression=f"postgresql_db_size_bytes{{{postgres_labels}}} / 1024^2",
            unit="MiBy",
        ),
        MetricQuery(
            identifier="database backends",
            expression=f"postgresql_backends{{{postgres_labels}}}",
            unit="{backend}",
        ),
        MetricQuery(
            identifier="commit rate",
            expression=f"rate(postgresql_commits_total{{{postgres_labels}}}[2m])",
            unit="{commit}/s",
        ),
        MetricQuery(
            identifier="rollback rate",
            expression=f"rate(postgresql_rollbacks_total{{{postgres_labels}}}[2m])",
            unit="{rollback}/s",
        ),
        MetricQuery(
            identifier="disk block reads",
            expression=(
                "sum(rate(postgresql_blocks_read_total{"
                f'{postgres_labels},source=~".*_read"}}[2m]))'
            ),
            unit="{block}/s",
        ),
    ]


def redis_queries() -> list[MetricQuery]:
    """Measure cache usage and availability."""
    return [
        MetricQuery(
            identifier="allocated memory",
            expression=f"redis_memory_used_bytes{{{_LOCAL_LABEL}}} / 1024^2",
            unit="MiBy",
        ),
        MetricQuery(
            identifier="connected clients",
            expression=f"redis_clients_connected{{{_LOCAL_LABEL}}}",
            unit="{client}",
        ),
        MetricQuery(
            identifier="command rate",
            expression=f"rate(redis_commands_processed_total{{{_LOCAL_LABEL}}}[2m])",
            unit="{command}/s",
        ),
        MetricQuery(
            identifier="key eviction rate",
            expression=f"rate(redis_keys_evicted_total{{{_LOCAL_LABEL}}}[2m])",
            unit="{key}/s",
        ),
        MetricQuery(
            identifier="uptime",
            expression=f"redis_uptime_seconds_total{{{_LOCAL_LABEL}}} / 60",
            unit="min",
        ),
    ]
