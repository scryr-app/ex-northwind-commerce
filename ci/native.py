"""Northwind commands for a single hosted runner. Actions owns scheduling and reuse."""

import json
import os
import shutil
import ssl
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

OUTPUT = Path("result").resolve()
UPSTREAM = Path("upstream").resolve()
REPORT = OUTPUT / "report.xml"
BASE_URL = "http://127.0.0.1:10000"
PYTHON = str(Path("api/.venv/bin/python").absolute())


def run(*args: str | Path, cwd: str = ".", check: bool = True) -> int:
    return subprocess.run(args, cwd=cwd, check=check).returncode


def check_case(name: str, status: int, message: str = "") -> int:
    root = ET.Element(
        "testsuite", name=name, tests="1", failures=str(int(bool(status)))
    )
    case = ET.SubElement(root, "testcase", name=name, classname="northwind")
    if status:
        ET.SubElement(case, "failure", message=message or f"{name} exited {status}")
    ET.ElementTree(root).write(REPORT, encoding="utf-8")
    return status


def merge(**reports: str) -> int:
    root = ET.Element("testsuites")
    status = 0
    for name, artifact in reports.items():
        source = UPSTREAM / artifact
        cases = list(ET.parse(source / "report.xml").iter("testcase"))
        if not cases:
            raise ValueError(f"No cases for {name}")
        suite = ET.SubElement(root, "testsuite", name=name, tests=str(len(cases)))
        for case in cases:
            case.set("classname", name + "." + case.get("classname", ""))
            suite.append(case)
        for tag, attr in (
            ("failure", "failures"),
            ("error", "errors"),
            ("skipped", "skipped"),
        ):
            suite.set(attr, str(len(suite.findall(f"testcase/{tag}"))))
        status |= int((source / "status").read_text())
    ET.ElementTree(root).write(REPORT, encoding="utf-8")
    return int(bool(status))


def install_api() -> None:
    run("python", "-m", "pip", "install", "uv==0.12.10")
    run(
        "uv",
        "sync",
        "--project",
        "api",
        "--locked",
        "--extra",
        "dev",
        "--no-install-project",
        "--python",
        sys.executable,
    )


def database(schema: Path, validate: bool = False) -> None:
    run(
        "docker",
        "run",
        "-d",
        "--name",
        "pg",
        "-p",
        "127.0.0.1:5432:5432",
        "-e",
        "POSTGRES_HOST_AUTH_METHOD=trust",
        "postgres:15",
    )
    for _ in range(90):
        if (
            run(
                "docker",
                "exec",
                "pg",
                "pg_isready",
                "-h",
                "127.0.0.1",
                "-U",
                "postgres",
                check=False,
            )
            == 0
        ):
            break
        time.sleep(1)
    run("docker", "cp", schema, "pg:/tmp/schema.sql")
    command = [
        "docker",
        "exec",
        "pg",
        "psql",
        "-U",
        "postgres",
        "-v",
        "ON_ERROR_STOP=1",
        "-f",
        "/tmp/schema.sql",
    ]
    run(*command)
    if validate:
        run(
            *command,
            "-c",
            "SELECT 1 / (count(*) = 3)::int FROM products; SELECT * FROM orders LIMIT 0",
        )


@contextmanager
def serve(healthy: bool, tls: bool = False) -> Generator[None]:
    static = Path("/tmp/site")
    app = Path("/tmp/app")
    static.mkdir()
    app.mkdir()
    for name, target in (("web", static), ("api", app)):
        package = (
            UPSTREAM / "deploy_preview-1" / f"{name}.tar"
            if tls
            else UPSTREAM / f"package_{name}-1/release.tar"
        )
        run("tar", "-xf", package, "-C", target)
    run("python", "-m", "zipfile", "-e", next(app.glob("*.whl")), "/tmp/service")
    if healthy:
        database(app / "schema.sql")
        run(
            "docker",
            "run",
            "-d",
            "--name",
            "redis",
            "-p",
            "127.0.0.1:6379:6379",
            "redis:7",
        )
        run("docker", "exec", "redis", "redis-cli", "ping")
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "PYTHONPATH": "/tmp/service",
        "STATIC_DIR": str(static),
        "APP_ENV": "integration",
        "DATABASE_URL": "postgresql://postgres@127.0.0.1:5432/postgres",
        "REDIS_URL": "redis://127.0.0.1:6379/0",
        "STRIPE_SECRET_KEY": "sk_test_stub",
        "METRICS_TOKEN": "integration-metrics-token",
    }
    args: list[str] = []
    origin = BASE_URL
    context = None
    if tls:
        run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                "/tmp/preview.key",
                "-out",
                "/tmp/preview.crt",
            ]
        )
        args = [
            "--ssl-keyfile",
            "/tmp/preview.key",
            "--ssl-certfile",
            "/tmp/preview.crt",
        ]
        origin = "https://127.0.0.1:10000"
        context = ssl.create_default_context(cafile="/tmp/preview.crt")
    proc = subprocess.Popen(
        [
            PYTHON,
            "-m",
            "uvicorn",
            "northwind_api.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            "10000",
            *args,
        ],
        env=env,
    )
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise RuntimeError("API exited before readiness")
            try:
                with urlopen(
                    origin + "/health/live", timeout=1, context=context
                ) as response:
                    if json.load(response) == {"api": "ok"}:
                        break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError("API readiness")
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def execute(job: str, parameter: str) -> int:
    if job == "web_dependencies":
        run("npm", "ci", "--no-fund", "--no-audit", cwd="web")
        run("npm", "ls", "--depth=0", cwd="web")
        run(
            "tar",
            "-cf",
            OUTPUT / "deps.tar",
            "node_modules",
            "package.json",
            "package-lock.json",
            cwd="web",
        )
    elif job == "api_dependencies":
        install_api()
        run("uv", "pip", "check", "--python", PYTHON)
        for name in ("uv.lock", "pyproject.toml"):
            shutil.copy(Path("api") / name, OUTPUT)
    elif job == "build_api":
        for dependency in (UPSTREAM / "api_dependencies-1").iterdir():
            shutil.copy(dependency, "api")
        os.environ["SOURCE_DATE_EPOCH"] = "946684800"
        run("python", "-m", "pip", "wheel", "--no-deps", "-w", OUTPUT, "api")
    elif job in {"build_storefront", "typecheck", "storefront_tests", "browser_tests"}:
        run("tar", "-xf", UPSTREAM / "web_dependencies-1/deps.tar", cwd="web")
        if job == "build_storefront":
            os.environ["VITE_API_URL"] = ""
            run(
                "npm",
                "exec",
                "--offline",
                "--",
                "vite",
                "build",
                "--outDir",
                OUTPUT,
                cwd="web",
            )
        elif job == "typecheck":
            return check_case(
                "typescript",
                run("node_modules/.bin/tsc", "-p", ".", cwd="web", check=False),
            )
        elif job == "storefront_tests":
            return run(
                "npm",
                "test",
                "--",
                "run",
                "--maxWorkers=2",
                "--minWorkers=1",
                "--reporter=junit",
                f"--outputFile={REPORT}",
                cwd="web",
                check=False,
            )
        else:
            Path("web/guest.config.ts").write_text(
                'import base from "./playwright.config";\n'
                'export default { ...base, use: { ...base.use, channel: "chrome" } };\n'
            )
            status = run(
                "npm",
                "run",
                "test:playwright",
                "--",
                "--workers=1",
                "--config=guest.config.ts",
                cwd="web",
                check=False,
            )
            shutil.copy("web/test-results/playwright/junit.xml", REPORT)
            return status
    elif job == "lint_api":
        run("python", "-m", "pip", "install", "ruff==0.14.10")
        return check_case(
            "ruff",
            run(
                "ruff", "check", "api/src", "api/tests", "--select", "E9,F", check=False
            ),
        )
    elif job == "api_tests":
        install_api()
        run(
            "python",
            "-m",
            "zipfile",
            "-e",
            next((UPSTREAM / "build_api-1").glob("*.whl")),
            "/tmp/service",
        )
        os.environ["PYTHONPATH"] = "/tmp/service"
        return run(
            PYTHON,
            "-m",
            "pytest",
            "-q",
            "-o",
            "pythonpath=",
            f"api/tests/test_{parameter}.py",
            f"--junitxml={REPORT}",
            check=False,
        )
    elif job == "migrate_database":
        schema = Path("api/migrations/001_initial.sql")
        database(schema, validate=True)
        shutil.copy(schema, OUTPUT / "schema.sql")
    elif job in {"package_api", "package_web"}:
        staging = UPSTREAM / "build_storefront-1"
        if job == "package_api":
            staging = UPSTREAM / "build_api-1"
            shutil.copy(UPSTREAM / "migrate_database-1/schema.sql", staging)
        elif not (staging / "index.html").is_file():
            raise ValueError("Missing storefront entry point")
        run(
            "tar",
            "--sort=name",
            "--mtime=@0",
            "--owner=0",
            "--group=0",
            "-cf",
            OUTPUT / "release.tar",
            "-C",
            staging,
            ".",
        )
    elif job == "integration":
        install_api()
        with serve(parameter == "healthy"):
            return run(
                PYTHON,
                "-m",
                "pytest",
                "-q",
                "tests/integration",
                "--dependency-state",
                parameter,
                f"--junitxml={REPORT}",
                check=False,
            )
    elif job == "vulnerability_policy":
        scan = OUTPUT / "scan.json"
        lock = "package-lock.json" if parameter == "web" else "uv.lock"
        directory = Path("/tmp/lockfiles")
        directory.mkdir()
        for name in (lock, "package.json" if parameter == "web" else "pyproject.toml"):
            shutil.copy(Path(parameter) / name, directory)
        run(
            "trivy",
            "fs",
            "--include-dev-deps",
            "--scanners",
            "vuln",
            "--format",
            "json",
            "--output",
            scan,
            directory,
        )
        result = next(
            r
            for r in json.loads(scan.read_text())["Results"]
            if Path(r["Target"]).name == lock
        )
        critical = sorted(
            {
                v["VulnerabilityID"]
                for v in result.get("Vulnerabilities", [])
                if v["Severity"] == "CRITICAL" and v.get("FixedVersion")
            }
        )
        return check_case(
            f"{parameter}-fixable-critical", int(bool(critical)), ", ".join(critical)
        )
    elif job == "unit_results":
        return merge(
            domain="api_tests-1",
            routes="api_tests-2",
            telemetry="api_tests-3",
            uptime="api_tests-4",
            vitest="storefront_tests-1",
        )
    elif job == "preview_gate":
        return merge(
            unit="unit_results-1",
            browser="browser_tests-1",
            healthy="integration-1",
            outage="integration-2",
            types="typecheck-1",
            lint="lint_api-1",
        )
    elif job == "deploy_preview":
        blocked = int((UPSTREAM / "preview_gate-1/status").read_text())
        if not blocked:
            install_api()
            for component in ("web", "api"):
                shutil.copy(
                    UPSTREAM / f"package_{component}-1/release.tar",
                    OUTPUT / f"{component}.tar",
                )
            with serve(True), urlopen(BASE_URL + "/health", timeout=5) as response:
                if json.load(response) != {
                    "api": "ok",
                    "postgres": "ok",
                    "redis": "ok",
                }:
                    raise RuntimeError("Unhealthy preview")
        (OUTPUT / "state").write_text("blocked" if blocked else "ready")
    elif job == "smoke_test":
        tree = ET.parse(UPSTREAM / "preview_gate-1/report.xml")
        suite = ET.SubElement(tree.getroot(), "testsuite", name="release", tests="1")
        case = ET.SubElement(
            suite,
            "testcase",
            name="deployed storefront, liveness and catalog",
            classname="smoke",
        )
        status = int((UPSTREAM / "preview_gate-1/status").read_text())
        if status:
            ET.SubElement(case, "skipped", message="Release gate failed")
        else:
            install_api()
            with serve(True, tls=True):
                os.environ.update(
                    UPTIME_URL="https://127.0.0.1:10000",
                    SSL_CERT_FILE="/tmp/preview.crt",
                )
                status = run(PYTHON, "scripts/check-uptime.py", check=False)
            if status:
                ET.SubElement(case, "failure", message="Uptime probe failed")
        tree.write(REPORT, encoding="utf-8")
        return status
    elif job == "release_gate":
        return merge(
            **{
                "preview": "smoke_test-1",
                "web-scan": "vulnerability_policy-1",
                "api-scan": "vulnerability_policy-2",
            }
        )
    else:
        raise ValueError(job)
    return 0


if __name__ == "__main__":
    OUTPUT.mkdir()
    exit_code = execute(sys.argv[1].rsplit("-", 1)[0], sys.argv[2])
    if REPORT.exists():
        if not list(ET.parse(REPORT).iter("testcase")):
            raise ValueError("Empty test output")
        (OUTPUT / "status").write_text(str(exit_code))
    elif exit_code:
        raise RuntimeError("Missing test output")
