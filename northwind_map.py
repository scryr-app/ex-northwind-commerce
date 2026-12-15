"""Build the Northwind diagrams and their evidence collectors."""

from scryr import (
    Classification,
    Connection,
    ConnectionType,
    CredentialRef,
    DeploymentTarget,
    Diagram,
    Environment,
    Forge,
    ForgeTask,
    ForgeTool,
    GitHubDeliveryCollector,
    JUnitCollector,
    Link,
    LocalService,
    Manifest,
    MetricQuery,
    MetricsCollector,
    PostHogSource,
    ProgrammingLanguage,
    PrometheusSource,
    SARIFCollector,
    SecretRequirement,
    SettingsCollector,
    TrivyCollector,
    TrivySecurity,
    UpperLimit,
    Url,
    WebFramework,
    current_environment,
    parse_version,
)
from scryr.delivery import (
    ActionsBuildSource,
    GitHubDelivery,
    GitHubRepository,
)


def _source_link(name: str, path: str) -> Link:
    return Link(
        title=name,
        http_url=Url(
            f"https://github.com/scryr-app/ex-northwind-commerce/blob/main/{path}"
        ),
    )


def _child(diagram: Diagram) -> Connection:
    return Connection(target=diagram, kind=ConnectionType.contains_diagram)


def _delivery(*artifacts: str) -> GitHubDelivery:
    return GitHubDelivery(
        repository=GitHubRepository(
            owner="scryr-app", identifier="ex-northwind-commerce"
        ),
        builds=ActionsBuildSource(
            workflow=".github/workflows/ci.yml", artifact_identifiers=list(artifacts)
        ),
    )


def _metrics(identifier: str, queries: list[MetricQuery]) -> MetricsCollector:
    return MetricsCollector(
        identifier=identifier,
        source=PrometheusSource(endpoint="http://127.0.0.1:19090"),
        environment="local",
        every_seconds=60,
        window_seconds=900,
        step_seconds=15,
        queries=queries,
    )


def _forge() -> Forge:
    return Forge(
        identifier="Northwind Commerce Service",
        description=(
            "Local development toolchain and common tasks for the Northwind Commerce sample."
        ),
        tools={
            "python": ForgeTool(version="3.12"),
            "node": ForgeTool(version="22"),
            "postgres": "16",
            "redis": "7",
        },
        env={
            "DATABASE_URL": "postgresql://northwind:northwind@localhost:5432/northwind",
            "REDIS_URL": "redis://localhost:6379/0",
            "VITE_API_URL": "http://localhost:8000",
            "STRIPE_SECRET_KEY": "sk_test_stub",
        },
        tasks={
            "dev": ForgeTask(
                description="Run the full local stack",
                run="docker compose up --build",
            ),
            "test:api": ForgeTask(
                description="Run the FastAPI test suite and write a JUnit report",
                run="uv run --extra dev pytest --junitxml=test-results/junit.xml",
                dir="api",
            ),
            "test:web": ForgeTask(
                description="Run the frontend test suite and write a JUnit report",
                run=(
                    "npm test -- --run --reporter=default --reporter=junit "
                    "--outputFile.junit=test-results/junit.xml"
                ),
                dir="web",
            ),
            "test:playwright": ForgeTask(
                description="Run the Chromium storefront journeys and write a JUnit report",
                run="npm run test:playwright",
                dir="web",
            ),
            "smoke": ForgeTask(
                description="Run the end-to-end smoke test",
                run="./scripts/smoke-test.sh",
            ),
        },
    )


def _analytics() -> PostHogSource:
    events = {
        "catalogViews": ("catalog_viewed", "Catalog views"),
        "cartUpdates": ("cart_updated", "Cart updates"),
        "checkoutStarts": ("checkout_started", "Checkout starts"),
        "paymentIntents": ("checkout_intent_created", "Stripe payment intents"),
        "stubbedIntents": ("checkout_intent_created", "Stubbed checkout intents"),
        "checkoutFailures": ("checkout_failed", "Checkout failures"),
    }
    # The event names are fixed literals from the table above.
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


def _api_test_collector(environment: Environment) -> JUnitCollector:
    """Select the local test evidence collected for this environment."""
    title, filename = {
        Environment.DEV: ("Unit Tests", "junit.xml"),
        Environment.STAGING: ("Staging API tests", "staging-junit.xml"),
        Environment.QA: ("QA API and domain tests", "qa-junit.xml"),
        Environment.PROD: ("Production smoke contract tests", "prod-junit.xml"),
    }[environment]
    return JUnitCollector(
        identifier="northwind-api-tests",
        title=title,
        report_path=f"api/test-results/{filename}",
    )


def _api_children() -> tuple[Diagram, Diagram, Diagram]:
    risk_scoring = Manifest(
        title="Checkout Risk Scoring",
        classification=Classification.internal_api,
        description=(
            "Scores the order from its total, quantity, shipping speed, and selected products."
        ),
        docs=[_source_link("Risk scoring", "api/src/northwind_api/risk.py")],
    )
    payment_client = Manifest(
        title="Stripe Payment Client",
        classification=Classification.sdk,
        description="Creates the payment intent for the selected order.",
        docs=[_source_link("Stripe client", "api/src/northwind_api/stripe_client.py")],
    )
    checkout_handler = Manifest(
        title="Checkout Endpoint",
        classification=Classification.rest,
        description=(
            "Validates the cart, scores checkout risk, creates a payment intent, and sends the "
            "order "
            "email."
        ),
        connections=[
            Connection(target=risk_scoring, kind=ConnectionType.calls),
            Connection(target=payment_client, kind=ConnectionType.calls),
        ],
        docs=[_source_link("Checkout handler", "api/src/northwind_api/main.py")],
    )
    northwind_checkout_detail = Diagram(
        title="Northwind Checkout Internals",
        manifests=[checkout_handler, risk_scoring, payment_client],
    )

    catalog_products = Manifest(
        title="Product Catalog",
        classification=Classification.source,
        description="An in-memory tuple of products supplies prices, inventory, and lead times.",
        docs=[_source_link("Catalog records", "api/src/northwind_api/catalog.py")],
    )
    catalog_endpoint = Manifest(
        title="Catalog Endpoint",
        classification=Classification.rest,
        description=(
            "GET /catalog validates each catalog record against ProductResponse and returns the "
            "list."
        ),
        connections=[
            Connection(target=catalog_products, kind=ConnectionType.pulls_from)
        ],
        docs=[
            _source_link("Catalog handler", "api/src/northwind_api/main.py"),
            _source_link("Product response schema", "api/src/northwind_api/schemas.py"),
        ],
    )
    northwind_catalog_detail = Diagram(
        title="Northwind Catalog Internals",
        manifests=[catalog_endpoint, catalog_products],
    )

    hosted_api_server = Manifest(
        title="Hosted Uvicorn Web Server",
        classification=Classification.internal_api,
        description="Runs FastAPI and serves the bundled React build from the same Docker image.",
        frameworks=[WebFramework.fastapi],
        docs=[_source_link("Container entry point", "Dockerfile")],
    )
    render_api_service = Manifest(
        title="Render Web Service",
        classification=Classification.public_api,
        description="The hosted demo deploys one Docker service and checks /health/live.",
        deployments=[DeploymentTarget.render],
        connections=[Connection(target=hosted_api_server, kind=ConnectionType.calls)],
        docs=[_source_link("Render service configuration", "render.yaml")],
    )

    api_reference_database = Manifest(
        title="PostgreSQL Database",
        classification=Classification.database,
        description=(
            "A separate database for this reference topology. The Compose sample initializes "
            "products "
            "and orders from SQL."
        ),
        docs=[
            _source_link("Local Compose database", "docker-compose.yml"),
            _source_link("Database schema", "api/migrations/001_initial.sql"),
        ],
    )
    api_reference_server = Manifest(
        title="Uvicorn Web Server",
        classification=Classification.internal_api,
        description=(
            "Runs FastAPI inside the reference pod. The /health endpoint checks the configured "
            "Postgres connection."
        ),
        frameworks=[WebFramework.fastapi],
        connections=[
            Connection(
                target=api_reference_database,
                kind=ConnectionType.calls,
                description=(
                    "Checks Postgres with SELECT 1. Catalog responses still use the in-memory "
                    "sample "
                    "data."
                ),
            ),
        ],
        docs=[
            _source_link(
                "FastAPI routes and health checks", "api/src/northwind_api/main.py"
            )
        ],
    )
    api_reference_pod = Manifest(
        title="Kubernetes API Pod",
        description=(
            "Reference workload that would run the Northwind Docker image with the Uvicorn entry "
            "point."
        ),
        deployments=[DeploymentTarget.k8s_cluster],
        connections=[
            Connection(
                target=api_reference_server,
                kind=ConnectionType.depends_on,
                description="The Uvicorn process runs inside the pod.",
            ),
        ],
        docs=[_source_link("Northwind Docker image", "Dockerfile")],
    )
    api_reference_service = Manifest(
        title="Kubernetes Service",
        classification=Classification.network_gateway,
        description="Reference entry point that would route HTTP traffic to the API pod.",
        deployments=[DeploymentTarget.k8s_cluster],
        connections=[Connection(target=api_reference_pod, kind=ConnectionType.calls)],
    )
    northwind_api_deployment = Diagram(
        title="Northwind API Deployment",
        description=(
            "The current Render service and a Kubernetes reference topology for the same API."
        ),
        manifests=[
            render_api_service,
            hosted_api_server,
            api_reference_service,
            api_reference_pod,
            api_reference_server,
            api_reference_database,
        ],
    )
    return northwind_api_deployment, northwind_checkout_detail, northwind_catalog_detail


def _service_children() -> tuple[Diagram, Diagram, Diagram, Diagram]:
    storefront_api_routes = Manifest(
        title="Storefront API Routes",
        classification=Classification.rest,
        description=(
            "FastAPI exposes GET /catalog for browsing and POST /checkout for payment intents."
        ),
        docs=[_source_link("API routes", "api/src/northwind_api/main.py")],
    )
    storefront_api_client = Manifest(
        title="Browser API Client",
        classification=Classification.sdk,
        description=(
            "Loads the catalog and submits checkout over HTTP using the configured API origin."
        ),
        connections=[
            Connection(target=storefront_api_routes, kind=ConnectionType.calls)
        ],
        docs=[_source_link("Storefront API client", "web/src/api.ts")],
    )
    storefront_bundle = Manifest(
        title="React Storefront",
        classification=Classification.web_ui,
        description="Renders the catalog, cart, and checkout in the buyer's browser.",
        connections=[
            Connection(target=storefront_api_client, kind=ConnectionType.calls)
        ],
        docs=[_source_link("Storefront application", "web/src/App.tsx")],
    )
    storefront_host = Manifest(
        title="Storefront Web Server",
        classification=Classification.public_api,
        description=(
            "FastAPI serves the production assets on Render. Vite serves the storefront during "
            "local "
            "development."
        ),
        deployments=[DeploymentTarget.render],
        connections=[
            Connection(
                target=storefront_bundle,
                kind=ConnectionType.pushes_to,
                description="Delivers HTML and JavaScript to the browser.",
            ),
        ],
        docs=[
            _source_link("Hosted image build", "Dockerfile"),
            _source_link("Local Vite service", "docker-compose.yml"),
        ],
    )
    northwind_storefront_deployment = Diagram(
        title="Northwind Storefront Deployment",
        manifests=[
            storefront_host,
            storefront_bundle,
            storefront_api_client,
            storefront_api_routes,
        ],
    )

    postgres_products_table = Manifest(
        title="Products Table",
        classification=Classification.datastore,
        description=(
            "Stores SKU, price, inventory, and lead time. The migration seeds three example "
            "products."
        ),
    )
    postgres_orders_table = Manifest(
        title="Orders Table",
        classification=Classification.datastore,
        description=(
            "Defines order totals, risk scores, and Stripe payment references for a persisted "
            "deployment."
        ),
    )
    postgres_container = Manifest(
        title="PostgreSQL 16 Container",
        classification=Classification.database,
        description=(
            "Docker Compose exposes Postgres on port 5432 and stores its files in the "
            "northwind-postgres volume."
        ),
        connections=[
            Connection(
                target=postgres_products_table, description="Hosts the products table."
            ),
            Connection(
                target=postgres_orders_table, description="Hosts the orders table."
            ),
        ],
        docs=[_source_link("Postgres service and named volume", "docker-compose.yml")],
    )
    postgres_initial_migration = Manifest(
        title="Initial SQL Migration",
        classification=Classification.job_processor,
        description="The Postgres image runs the mounted SQL during first initialization.",
        connections=[
            Connection(target=postgres_container, kind=ConnectionType.pushes_to)
        ],
        docs=[_source_link("Initial migration", "api/migrations/001_initial.sql")],
    )
    northwind_postgres_deployment = Diagram(
        title="Northwind PostgreSQL Deployment",
        description="Local Compose database initialization and the schema defined by the sample.",
        manifests=[
            postgres_initial_migration,
            postgres_container,
            postgres_products_table,
            postgres_orders_table,
        ],
    )

    redis_container = Manifest(
        title="Redis 7 Container",
        classification=Classification.cache_store,
        description="Docker Compose exposes the local Redis instance on port 6379.",
        docs=[_source_link("Redis service", "docker-compose.yml")],
    )
    redis_api_probe = Manifest(
        title="FastAPI Redis Health Probe",
        classification=Classification.rest,
        description=(
            "The /health route uses REDIS_URL and issues PING to report cache availability."
        ),
        connections=[Connection(target=redis_container, kind=ConnectionType.calls)],
        docs=[
            _source_link("Dependency health checks", "api/src/northwind_api/main.py")
        ],
    )
    redis_telemetry = Manifest(
        title="Redis Metrics Receiver",
        classification=Classification.monitoring,
        description=(
            "The local OpenTelemetry Collector scrapes Redis for memory, clients, commands, "
            "evictions, and uptime."
        ),
        connections=[
            Connection(target=redis_container, kind=ConnectionType.pulls_from)
        ],
        docs=[
            _source_link(
                "Local telemetry collector", "infra/monitoring/collector.local.yml"
            )
        ],
    )
    northwind_redis_deployment = Diagram(
        title="Northwind Redis Deployment",
        manifests=[redis_api_probe, redis_container, redis_telemetry],
    )

    payment_stub = Manifest(
        title="Local Payment Stub",
        classification=Classification.sdk,
        description=(
            "Returns a stub payment intent without a Stripe request. The hosted demo also uses "
            "this "
            "mode."
        ),
        docs=[_source_link("Hosted payment mode", "render.yaml")],
    )
    stripe_payment_endpoint = Manifest(
        title="Stripe Payment Intents API",
        classification=Classification.public_api,
        description="Creates a Stripe payment intent when a provider key is configured.",
        website=[
            Link(
                title="Stripe API",
                http_url=Url("https://docs.stripe.com/api/payment_intents"),
            )
        ],
    )
    payment_intent_adapter = Manifest(
        title="Payment Intent Adapter",
        classification=Classification.sdk,
        description="Uses the local stub by default or calls Stripe with the configured key.",
        connections=[
            Connection(target=payment_stub, kind=ConnectionType.calls),
            Connection(target=stripe_payment_endpoint, kind=ConnectionType.calls),
        ],
        docs=[_source_link("Payment client", "api/src/northwind_api/stripe_client.py")],
    )
    payment_risk_gate = Manifest(
        title="Checkout Risk Gate",
        classification=Classification.internal_api,
        description=(
            "Checkout scores the cart and rejects blocked orders before creating a payment intent."
        ),
        connections=[
            Connection(target=payment_intent_adapter, kind=ConnectionType.calls)
        ],
        docs=[
            _source_link("Checkout handler", "api/src/northwind_api/main.py"),
            _source_link("Risk scoring", "api/src/northwind_api/risk.py"),
        ],
    )
    northwind_payments_deployment = Diagram(
        title="Northwind Payments Integration",
        manifests=[
            payment_risk_gate,
            payment_intent_adapter,
            payment_stub,
            stripe_payment_endpoint,
        ],
    )
    return (
        northwind_storefront_deployment,
        northwind_postgres_deployment,
        northwind_redis_deployment,
        northwind_payments_deployment,
    )


def _build() -> tuple[
    Forge, Diagram, Diagram, Diagram, Diagram, Diagram, Diagram, Diagram, Diagram
]:
    environment = current_environment()
    environment_name = (
        "QA" if environment == Environment.QA else environment.value.title()
    )
    repo_url = Url("https://github.com/scryr-app/ex-northwind-commerce")
    local_deployments = [DeploymentTarget.unknown, DeploymentTarget.terraform]
    app_deployments = [DeploymentTarget.render, *local_deployments]
    local_label = 'deployment_environment_name="local"'
    catalog_labels = f'job="northwind-api",{local_label},route="/catalog"'
    catalog_requests = "northwind_http_requests_total"
    catalog_duration = "northwind_http_request_duration_seconds"
    catalog_rate = f"sum(rate({catalog_requests}{{{catalog_labels}}}[5m]))"
    postgres_labels = f'{local_label},postgresql_database_name="northwind"'

    def catalog_error_percentage(status_class: int) -> str:
        errors = f'sum(rate({catalog_requests}{{{catalog_labels},status_code=~"{status_class}.."}}[5m]))'
        return f"100 * ({errors} or (0 * {catalog_rate})) / ({catalog_rate} > 0)"

    northwind_forge = _forge()
    northwind_api_deployment, northwind_checkout_detail, northwind_catalog_detail = (
        _api_children()
    )
    (
        northwind_storefront_deployment,
        northwind_postgres_deployment,
        northwind_redis_deployment,
        northwind_payments_deployment,
    ) = _service_children()

    northwind_api = Manifest(
        identifier="northwind-commerce/api",
        title="nwapi",
        connections=[
            _child(northwind_api_deployment),
            _child(northwind_checkout_detail),
            _child(northwind_catalog_detail),
        ],
        local_services=[
            LocalService(
                id="northwind-api",
                title="Northwind API",
                start=["mise", "run", "metrics:api"],
                health="http://127.0.0.1:8001/health/live",
            ),
        ],
        classification=Classification.internal_api,
        forges=[northwind_forge],
        description=(
            f"{environment_name} · FastAPI service for the storefront's product catalog, "
            "orders, risk controls, and checkout."
        ),
        languages=[ProgrammingLanguage.python],
        frameworks=[WebFramework.fastapi],
        deployments=app_deployments,
        owners="Commerce",
        docs=[
            _source_link("FastAPI entry point", "api/src/northwind_api/main.py"),
            _source_link("Architecture", "docs/architecture.md"),
            _source_link("Runbook", "docs/runbook.md"),
        ],
        website=[
            Link(title="Source", http_url=repo_url),
            Link(
                title="Grafana",
                http_url=Url(
                    "https://nimbleomelette894.grafana.net/d/northwind-observability/northwind-commerce"
                ),
            ),
        ],
        delivery=_delivery("api-test-results"),
        security=TrivySecurity(report_path="test-results/security/api-trivy.json"),
        secrets=[
            SecretRequirement(identifier=name, environment="local")
            for name in (
                "DATABASE_URL",
                "STRIPE_SECRET_KEY",
                "STRIPE_WEBHOOK_SECRET",
                "TURNSTILE_SECRET_KEY",
                "RESEND_API_KEY",
                "METRICS_TOKEN",
                "OTEL_EXPORTER_OTLP_HEADERS",
            )
        ],
        collectors=[
            _metrics(
                "northwind-catalog-runtime",
                [
                    *[
                        MetricQuery(
                            identifier=f"p{round(quantile * 100)} latency",
                            expression=(
                                f"histogram_quantile({quantile}, sum by (le) (rate("
                                f"{catalog_duration}_bucket{{{catalog_labels}}}[5m])))"
                            ),
                            unit="s",
                            threshold=UpperLimit(value=0.5)
                            if quantile == 0.95
                            else None,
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
                ],
            ),
            SettingsCollector(
                identifier="northwind-api-dotenv-example",
                report_path="test-results/settings/api-dotenv-example.json",
                public_env_vars={"APP_ENV": "APP_ENV", "CORS_ORIGINS": "CORS_ORIGINS"},
            ),
            SettingsCollector(
                identifier="northwind-api-compose",
                report_path="test-results/settings/api-compose.json",
                public_env_vars={"CORS_ORIGINS": "CORS_ORIGINS"},
            ),
            GitHubDeliveryCollector(identifier="northwind-api-delivery"),
            _api_test_collector(environment),
            TrivyCollector(identifier="northwind-api-security"),
            TrivyCollector(
                identifier="northwind-api-base-image",
                report_path="test-results/security/api-image-trivy.json",
            ),
        ],
    )

    northwind_web = Manifest(
        analytics=_analytics(),
        identifier="northwind-commerce/web",
        title="northwind-web",
        local_services=[
            LocalService(
                id="northwind-web",
                title="Northwind storefront",
                start=["mise", "run", "runtime:web"],
                health="http://127.0.0.1:5173/",
            ),
        ],
        classification=Classification.public_ui,
        forges=[northwind_forge],
        connections=[
            northwind_api,
            _child(northwind_storefront_deployment),
        ],
        description=(
            "React/Vite B2B storefront for browsing Northwind products, building carts, and "
            "checking "
            "out through the API."
        ),
        languages=[ProgrammingLanguage.typescript],
        deployments=app_deployments,
        owners="Commerce",
        docs=[
            _source_link("Storefront source", "web/src/App.tsx"),
            _source_link("API client", "web/src/api.ts"),
            _source_link("Project README", "README.md"),
        ],
        website=[Link(title="Source", http_url=repo_url)],
        delivery=_delivery("web-test-results", "web-playwright-results"),
        security=TrivySecurity(report_path="test-results/security/web-trivy.json"),
        collectors=[
            SettingsCollector(
                identifier="northwind-web-dockerfile",
                report_path="test-results/settings/web-dockerfile.json",
                public_env_vars={"VITE_API_URL": "VITE_API_URL"},
            ),
            SettingsCollector(
                identifier="northwind-web-dotenv-example",
                report_path="test-results/settings/web-dotenv-example.json",
                public_env_vars={
                    "VITE_API_URL": "VITE_API_URL",
                    "VITE_APP_ENV": "VITE_APP_ENV",
                },
            ),
            SettingsCollector(
                identifier="northwind-web-compose",
                report_path="test-results/settings/web-compose.json",
                public_env_vars={"VITE_API_URL": "VITE_API_URL"},
            ),
            GitHubDeliveryCollector(identifier="northwind-web-delivery"),
            JUnitCollector(
                identifier="northwind-web-tests",
                title="Unit Tests",
                report_path="web/test-results/junit.xml",
            ),
            JUnitCollector(
                identifier="northwind-web-playwright",
                title="Playwright",
                report_path="web/test-results/playwright/junit.xml",
            ),
            TrivyCollector(identifier="northwind-web-security"),
            TrivyCollector(
                identifier="northwind-web-base-image",
                report_path="test-results/security/web-image-trivy.json",
            ),
            SARIFCollector(
                identifier="Grype",
                report_path="test-results/security/web-grype.sarif",
            ),
        ],
    )

    northwind_postgres = Manifest(
        identifier="northwind-commerce/postgres",
        title="northwind-postgres",
        collectors=[
            _metrics(
                "northwind-postgres-runtime",
                [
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
                ],
            ),
        ],
        classification=Classification.database,
        forges=[northwind_forge],
        connections=[
            northwind_api,
            _child(northwind_postgres_deployment),
        ],
        description=(
            "PostgreSQL database for catalog, customer, and order state, managed through SQL "
            "migrations under api/migrations."
        ),
        version=parse_version("16.0.0"),
        languages=[ProgrammingLanguage.sql],
        deployments=local_deployments,
        owners="Commerce",
        docs=[
            _source_link("Initial migration", "api/migrations/001_initial.sql"),
        ],
        website=[Link(title="Source", http_url=repo_url)],
    )

    northwind_redis = Manifest(
        identifier="northwind-commerce/cache",
        title="northwind-cache",
        collectors=[
            _metrics(
                "northwind-redis-runtime",
                [
                    MetricQuery(
                        identifier="allocated memory",
                        expression=f"redis_memory_used_bytes{{{local_label}}} / 1024^2",
                        unit="MiBy",
                    ),
                    MetricQuery(
                        identifier="connected clients",
                        expression=f"redis_clients_connected{{{local_label}}}",
                        unit="{client}",
                    ),
                    MetricQuery(
                        identifier="command rate",
                        expression=f"rate(redis_commands_processed_total{{{local_label}}}[2m])",
                        unit="{command}/s",
                    ),
                    MetricQuery(
                        identifier="key eviction rate",
                        expression=f"rate(redis_keys_evicted_total{{{local_label}}}[2m])",
                        unit="{key}/s",
                    ),
                    MetricQuery(
                        identifier="uptime",
                        expression=f"redis_uptime_seconds_total{{{local_label}}} / 60",
                        unit="min",
                    ),
                ],
            ),
            JUnitCollector(
                identifier="northwind-cache-tests",
                title="Cache Demo",
                report_path="api/test-results/cache-demo.xml",
            ),
        ],
        classification=Classification.cache_store,
        forges=[northwind_forge],
        connections=[
            northwind_api,
            _child(northwind_redis_deployment),
        ],
        description="Redis cache used by the API for low-latency workflow and checkout support.",
        version=parse_version("7.0.0"),
        languages=[ProgrammingLanguage.c],
        deployments=local_deployments,
        owners="Commerce",
        website=[Link(title="Source", http_url=repo_url)],
    )

    stripe_integration = Manifest(
        identifier="northwind-commerce/payments",
        title="stripe-integration",
        collectors=[
            JUnitCollector(
                identifier="northwind-payments-tests",
                title="Payments Demo",
                report_path="api/test-results/payments-demo.xml",
            )
        ],
        classification=Classification.public_api,
        forges=[northwind_forge],
        connections=[
            northwind_api,
            _child(northwind_payments_deployment),
        ],
        description=(
            "Stripe test-mode payment integration guarded by order velocity, high-value purchase, "
            "and "
            "expedited shipping risk controls."
        ),
        deployments=[DeploymentTarget.unknown],
        owners="Commerce",
        docs=[
            _source_link("Stripe client", "api/src/northwind_api/stripe_client.py"),
            _source_link("Risk controls", "api/src/northwind_api/risk.py"),
        ],
        website=[Link(title="Stripe Docs", http_url=Url("https://stripe.com/docs"))],
    )

    northwind_commerce_diagram = Diagram(
        title="Northwind Commerce Diagram",
        manifests=[
            northwind_web,
            northwind_api,
            northwind_postgres,
            northwind_redis,
            stripe_integration,
        ],
    )

    return (
        northwind_forge,
        northwind_commerce_diagram,
        northwind_api_deployment,
        northwind_checkout_detail,
        northwind_catalog_detail,
        northwind_storefront_deployment,
        northwind_postgres_deployment,
        northwind_redis_deployment,
        northwind_payments_deployment,
    )


# Named exports let Scryr preserve diagram IDs and discover Runtime services.
(
    northwind_forge,
    northwind_commerce_diagram,
    northwind_api_deployment,
    northwind_checkout_detail,
    northwind_catalog_detail,
    northwind_storefront_deployment,
    northwind_postgres_deployment,
    northwind_redis_deployment,
    northwind_payments_deployment,
) = _build()

(
    northwind_web,
    northwind_api,
    northwind_postgres,
    northwind_redis,
    stripe_integration,
) = northwind_commerce_diagram.manifests

(
    render_api_service,
    hosted_api_server,
    api_reference_service,
    api_reference_pod,
    api_reference_server,
    api_reference_database,
) = northwind_api_deployment.manifests
checkout_handler, risk_scoring, payment_client = northwind_checkout_detail.manifests
catalog_endpoint, catalog_products = northwind_catalog_detail.manifests
(
    storefront_host,
    storefront_bundle,
    storefront_api_client,
    storefront_api_routes,
) = northwind_storefront_deployment.manifests
(
    postgres_initial_migration,
    postgres_container,
    postgres_products_table,
    postgres_orders_table,
) = northwind_postgres_deployment.manifests
redis_api_probe, redis_container, redis_telemetry = northwind_redis_deployment.manifests
(
    payment_risk_gate,
    payment_intent_adapter,
    payment_stub,
    stripe_payment_endpoint,
) = northwind_payments_deployment.manifests
