"""Compare saved execution logs and normalized evidence for the Northwind DAG."""

import argparse
import json
from collections import Counter
from pathlib import Path


def cases(path: Path) -> Counter[tuple[str, str, str]]:
    report = json.loads(path.read_bytes())["report"]
    if report["scope"] != "northwind-ci" or not report["data"]["cases"]:
        raise ValueError(f"Missing Northwind cases in {path}")
    return Counter(
        (item["suite"], item["name"], item["status"]) for item in report["data"]["cases"]
    )


def check(folder: Path, mode: str, cacheable: set[str], boxlite: bool) -> dict[str, object]:
    log = (folder / f"{mode}.log").read_text().splitlines()
    events = [
        json.loads(line.removeprefix("scryr-job ")) for line in log if line.startswith("scryr-job ")
    ]
    jobs = [e for e in events if e["phase"] == "job"]
    hits = {e["id"] for e in jobs if e["cache"] == "hit"}
    expected = {
        "cold": set(),
        "warm": cacheable,
        "css": cacheable - {"build_storefront-1", "package_web-1"},
        "corrupt": cacheable - {"build_storefront-1"},
    }[mode]
    if len(jobs) != 24 or len({e["id"] for e in jobs}) != 24 or hits != expected:
        raise ValueError(f"{folder}/{mode}: unexpected graph or cache hits {hits}")
    if mode == "corrupt" and not any(
        e["id"] == "build_storefront-1" and e["reason"] == "invalid" for e in jobs
    ):
        raise ValueError("Expected a detected invalid storefront cache entry")
    starts = [e["machine"] for e in events if e["phase"] == "start" and e["status"] == 0]
    deleted = [e["machine"] for e in events if e["phase"] == "delete" and e["status"] == 0]
    if len(set(starts)) != 24 - len(hits) or sorted(starts) != sorted(deleted):
        raise ValueError(f"{folder}/{mode}: unexpected guest count or incomplete teardown")
    if boxlite and [e["boxes"] for e in events if e["phase"] == "inventory"] != [0]:
        raise ValueError(f"{mode}: BoxLite inventory was not confirmed empty")
    return {"guests": len(starts), "hits": sorted(hits), "rebuilt": sorted(cacheable - hits)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("smolvm", type=Path, help="Directory containing verified-plan.json")
    parser.add_argument("boxlite", type=Path, help="Directory containing plan.json")
    args = parser.parse_args()
    plan = json.loads((args.smolvm / "verified-plan.json").read_bytes())
    if plan != json.loads((args.boxlite / "plan.json").read_bytes()):
        raise ValueError("The two collector plans differ")
    cacheable = {n["id"] for n in plan["nodes"] if n["cache"] == "auto"}
    reference = cases(args.smolvm / "cold.json")
    summary = {}
    for mode in ("cold", "warm", "css", "corrupt"):
        result = check(args.boxlite, mode, cacheable, True)
        if mode != "corrupt":
            if result != check(args.smolvm, mode, cacheable, False):
                raise ValueError(f"{mode}: runtime cache behavior differs")
            if reference != cases(args.smolvm / f"{mode}.json"):
                raise ValueError(f"{mode}: SmolVM case outcomes changed")
        if reference != cases(args.boxlite / f"{mode}.json"):
            raise ValueError(f"{mode}: BoxLite case outcomes differ")
        summary[mode] = result
    print(
        json.dumps(
            {
                "outcomes": Counter(status for _, _, status in reference.elements()),
                "boxlite": summary,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
