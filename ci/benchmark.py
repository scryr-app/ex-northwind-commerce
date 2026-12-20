"""Collect three Northwind runs while preserving the release gate result."""

import json
import os
from pathlib import Path
import subprocess
import sys
import time

OUTPUT = Path("benchmark")
CACHEABLE = {
    "api_dependencies-1",
    "web_dependencies-1",
    "build_api-1",
    "build_storefront-1",
    "migrate_database-1",
    "package_api-1",
    "package_web-1",
}


def measure(mode: str) -> dict:
    cache = OUTPUT / ("preload-cache" if mode == "preload" else "result-cache")
    report = OUTPUT / f"{mode}.json"
    log = OUTPUT / f"{mode}.log"
    started = time.monotonic()
    with report.open("wb") as stdout, log.open("wb") as stderr:
        result = subprocess.run(
            [sys.executable, "ci/run.py"],
            env={**os.environ, "SCRYR_JOB_CACHE": str(cache.resolve())},
            stdout=stdout,
            stderr=stderr,
            check=False,
        )
    elapsed = time.monotonic() - started
    lines = log.read_text(errors="replace").splitlines()
    if not report.stat().st_size:
        raise RuntimeError(f"{mode} produced no report\n" + "\n".join(lines[-40:]))
    cases = json.loads(report.read_text())["report"]["data"]["cases"]
    events = [json.loads(line[10:]) for line in lines if line.startswith("scryr-job {")]
    jobs = {row["id"]: row for row in events if row["phase"] == "job"}
    hits = {name for name, job in jobs.items() if job["cache"] == "hit"}
    failures = [case["name"] for case in cases if case["status"] in ("failed", "error")]
    expected = CACHEABLE if mode == "warm" else set()
    if len(jobs) != 24 or hits != expected:
        raise RuntimeError(f"{mode}: {len(jobs)} jobs and hits {sorted(hits)}")
    if not cases or result.returncode != int(bool(failures)):
        raise RuntimeError(f"{mode}: unexpected collector status {result.returncode}")
    return {
        "jobs": jobs,
        "hits": sorted(hits),
        "failed": failures,
        "cases": len(cases),
        "cli_wrapper_s": round(elapsed, 3),
        "scheduler_ms": max(job["end_ms"] for job in jobs.values()),
    }


def main() -> int:
    OUTPUT.mkdir(exist_ok=True)
    results = {}
    for mode in ("preload", "cold", "warm"):
        print(f"Starting {mode}", flush=True)
        results[mode] = measure(mode)
        (OUTPUT / "summary.json").write_text(json.dumps(results, indent=2) + "\n")
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as summary:
        for mode, run in results.items():
            print(
                f"### {mode} · {run['scheduler_ms']} ms · {len(run['hits'])}/7 hits\n",
                f"\n{run['cases']} cases, failures {run['failed']}\n",
                file=summary,
            )
        print("| Job | Cold (ms) | Warm (ms) | Warm cache |", file=summary)
        print("|---|---:|---:|---|", file=summary)
        for name, cold in sorted(results["cold"]["jobs"].items()):
            warm = results["warm"]["jobs"][name]
            state = "HIT" if name in results["warm"]["hits"] else "fresh"
            print(f"| {name} | {cold['ms']} | {warm['ms']} | {state} |", file=summary)
    return int(any(run["failed"] for run in results.values()))


if __name__ == "__main__":
    sys.exit(main())
