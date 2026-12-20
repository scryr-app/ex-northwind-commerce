"""Fast contract tests. No guest, network, Docker or external scanner required."""

import hashlib
import json
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

from run import CI, snapshot
from scryr.jobs import JUnitReport
from scryr.jobs.plan import compile_plan, load_manifest


class ReleaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.jobs = load_manifest(CI / "index.scry")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.enterContext(patch.dict(os.environ, SCRYR_JOB_OUTPUT=str(self.root)))

    def test_graph_is_connected_and_cache_only_reuses_build_inputs_and_packages(self) -> None:
        plan = compile_plan(self.jobs, "northwind-ci")
        nodes = {n["id"]: n for n in plan["nodes"]}
        self.assertEqual(len(nodes), 24)
        self.assertEqual(
            {n["function"] for n in nodes.values() if n["cache"] == "auto"},
            {
                "api_dependencies",
                "web_dependencies",
                "build_api",
                "build_storefront",
                "migrate_database",
                "package_web",
                "package_api",
            },
        )
        pending = [plan["root"]]
        seen = set()
        while pending:
            name = pending.pop()
            if name not in seen:
                seen.add(name)
                pending.extend(
                    port["node"] for port in nodes[name]["inputs"].values() if "node" in port
                )
        self.assertEqual(seen, set(nodes))

    def test_only_declared_source_content_changes_snapshot(self) -> None:
        src = self.root / "app.ts"
        src.write_text("one")
        archive = self.root / "src.tar"
        snapshot(self.root, ["*.ts"], archive)
        original = archive.read_bytes()
        src.touch()
        (self.root / ".env").write_text("unrelated")
        snapshot(self.root, ["*.ts"], archive)
        self.assertEqual(original, archive.read_bytes())
        src.write_text("two")
        snapshot(self.root, ["*.ts"], archive)
        self.assertNotEqual(original, archive.read_bytes())

    def test_blocked_preview_preserves_assertion_and_skips_smoke(self) -> None:
        gate = self.jobs["check"]("types", 1, "bad types")
        web = self.jobs["WebPackage"](path=self.root)
        api = self.jobs["ApiPackage"](path=self.root)
        preview = self.jobs["deploy_preview"](web, api, gate)
        self.assertEqual((preview.path / "state").read_text(), "blocked")
        report: JUnitReport = self.jobs["smoke_test"](preview, gate, self.root / "missing")
        self.assertEqual(report.exit_code, 1)
        tree = ET.parse(report.path)
        self.assertEqual(len(tree.findall(".//failure")), 1)
        self.assertEqual(len(tree.findall(".//skipped")), 1)

    def test_release_rejects_mismatched_evidence_and_fixable_critical(self) -> None:
        lock = self.root / "uv.lock"
        lock.write_text("locked")
        scan = self.root / "scan.json"
        scan.write_text(
            json.dumps(
                {
                    "lock_sha256": hashlib.sha256(lock.read_bytes()).hexdigest(),
                    "findings": [
                        {"Severity": "CRITICAL", "FixedVersion": "2", "VulnerabilityID": "test-id"}
                    ],
                }
            )
        )
        policy = self.jobs["vulnerability_policy"]
        failure = policy(lock, scan, "api")
        lock.write_text("changed")
        with self.assertRaisesRegex(ValueError, "lockfile"):
            policy(lock, scan, "api")
        smoke = self.jobs["check"]("smoke", 0)
        web = self.jobs["check"]("web", 0)
        result = self.jobs["release_gate"](smoke, web, failure)
        self.assertEqual(result.exit_code, 1)
        self.assertEqual(len(ET.parse(result.path).findall(".//testcase")), 3)


if __name__ == "__main__":
    unittest.main()
