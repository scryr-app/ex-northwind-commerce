"""Stage only declared Northwind sources for the file-based Scryr trial adapter."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from scryr.jobs.plan import compile_plan, load_manifest

CI = Path(__file__).resolve().parent
ROOT = CI.parent
STATE = ROOT / ".scryr" / "northwind-ci"


def snapshot(base: Path, patterns: list[str], archive: Path) -> None:
    with tarfile.open(archive, "w") as tar:
        for pattern in patterns:
            matches = sorted(base.glob(pattern))
            if not matches:
                raise FileNotFoundError(pattern)
            for path in matches:
                if not path.is_file() or path.resolve() != path:
                    raise ValueError(f"Expected a regular source file: {path}")
                info = tarfile.TarInfo(path.relative_to(base).as_posix())
                info.size = path.stat().st_size
                with path.open("rb") as data:
                    tar.addfile(info, data)


def scan(inputs: Path, component: str, files: tuple[str, str]) -> None:
    with tempfile.TemporaryDirectory() as folder:
        for name in files:
            shutil.copyfile(inputs / name, Path(folder) / name)
        data = subprocess.check_output(
            [
                "trivy",
                "fs",
                "--offline-scan",
                "--skip-db-update",
                "--skip-version-check",
                "--no-progress",
                "--scanners",
                "vuln",
                "--include-dev-deps",
                "--format",
                "json",
                folder,
            ]
        )
    lock = files[1]
    result = next(item for item in json.loads(data)["Results"] if Path(item["Target"]).name == lock)
    report = {
        "lock_sha256": hashlib.sha256((inputs / lock).read_bytes()).hexdigest(),
        "findings": result.get("Vulnerabilities", []),
    }
    (inputs / f"{component}.json").write_text(json.dumps(report, sort_keys=True))


def build_image(recipe: str, dependencies: dict[str, tuple[str, str]]) -> None:
    """Resolve the image once. Keep only its verified archive for subsequent runs."""
    with tempfile.TemporaryDirectory(dir=STATE) as folder:
        stage = Path(folder).resolve()
        context = stage / "image"
        context.mkdir()
        (context / "Dockerfile").write_text(recipe)
        for component, files in dependencies.items():
            for name in files:
                shutil.copyfile(ROOT / component / name, context / name)
        architecture = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "amd64"}[platform.machine()]
        tag = "northwind-scryr:ci"
        subprocess.run(
            ["docker", "build", "--platform", f"linux/{architecture}", "-t", tag, context], check=True
        )
        image = stage / "northwind.tar"
        subprocess.run(["docker", "save", "-o", image, tag], check=True)
        with image.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        image.replace(STATE / image.name)
        (STATE / "sha256").write_text(digest + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--plan", action="store_true", help="Compile the graph without launching any tools"
    )
    action.add_argument(
        "--build-image", action="store_true", help="Build and save the offline worker"
    )
    args = parser.parse_args()
    entrypoint = CI / "index.scry"
    declarations = load_manifest(entrypoint)
    plan = compile_plan(declarations, "northwind-ci")
    if args.plan:
        print(json.dumps(plan, indent=2, sort_keys=True))
        return 0

    STATE.mkdir(parents=True, exist_ok=True)
    dependencies = declarations["DEPENDENCIES"]
    if args.build_image:
        build_image(declarations["IMAGE"], dependencies)
        return 0

    env = os.environ.copy()
    if "SCRYR_BOXLITE_IMAGE" not in env:
        if not (STATE / "sha256").exists():
            parser.error("Build the worker with --build-image first")
        env["SCRYR_BOXLITE_IMAGE"] = str(STATE / "northwind.tar")
        env["SCRYR_BOXLITE_SHA256"] = (STATE / "sha256").read_text().strip()
    if not env.get("SCRYR_BOXLITE_SHA256"):
        parser.error("Supply SCRYR_BOXLITE_SHA256 for an external archive")
    if not env.get("SCRYR_BOXLITE_STATE"):
        # Keep the SDK's runtime and imported layers separate from other local boxes.
        private = Path.home() / ".scryr" / "nw-box"
        private.mkdir(mode=0o700, parents=True, exist_ok=True)
        env["SCRYR_BOXLITE_STATE"] = str(private)
    env.setdefault("SCRYR_JOB_CACHE", str(STATE / "cache"))
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder).resolve()
        shutil.copyfile(entrypoint, stage / entrypoint.name)
        inputs = stage / "inputs"
        inputs.mkdir()
        for name, (base, patterns) in declarations["SOURCES"].items():
            snapshot(ROOT / base, patterns, inputs / f"{name}.tar")
        for path in declarations["FILES"]:
            shutil.copyfile(ROOT / path, inputs / Path(path).name)
        for component, files in dependencies.items():
            for name in files:
                shutil.copyfile(ROOT / component / name, inputs / name)
            scan(inputs, component, files)
        revision = subprocess.check_output(
            ["git", "-C", ROOT, "rev-parse", "HEAD"], text=True
        ).strip()
        return subprocess.run(
            [
                env.get("SCRYR_CLI", "scryr"),
                "collect",
                plan["collector"],
                "--runtime",
                "boxlite",
                "--dry-run",
                "--json",
                "--git-commit-sha",
                revision,
                "--manifest-dir",
                stage,
                "--scryr-dir",
                STATE / "cli",
            ],
            env=env,
            check=False,
        ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
