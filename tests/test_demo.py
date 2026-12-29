"""Offline acceptance tests for the fictional notebook campaign."""

import csv
import json
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent import evidence
from agent.demo_data import EXAMPLE, build
from agent.trace_review import Replay


class Demo(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name)
        subprocess.run(
            [sys.executable, "-B", "-S", "-m", "agent", "--out", tmp.name],
            cwd=EXAMPLE.parents[1],
            check=True,
            stdout=subprocess.PIPE,
        )
        with (cls.out / "plans.csv").open(encoding="utf8", newline="") as stream:
            cls.rows = {r["case_id"]: r for r in csv.DictReader(stream)}

    def test_snapshot(self):
        for name in ("plans.csv", "checks.json"):
            self.assertEqual(
                (self.out / name).read_bytes(), (EXAMPLE.parent / "expected" / name).read_bytes()
            )

    def test_offline(self):
        report = json.loads((self.out / "checks.json").read_text())
        self.assertEqual(report["model_usage"]["calls"], 0)
        self.assertEqual(report["model_usage"]["fixture_steps"], 8)
        self.assertEqual(set(self.rows), {"compare", "pending", "margin", "limited"})

    def test_shared_cap(self):
        row = self.rows["compare"]
        costs = {
            a["ad_variant_id"]: a["allocation_usd"] for a in json.loads(row["allocations_json"])
        }
        self.assertEqual(costs, {"compare-paper": 55, "compare-binding": 30})
        self.assertEqual(sum(costs.values()) + float(row["unallocated_budget_usd"]), 100)

    def test_cutoff(self):
        row = self.rows["pending"]
        self.assertNotIn("-future", str(row))
        self.assertIn("return rate pending", row["rationale"])
        self.assertEqual(json.loads(row["allocations_json"]), [])

    def test_negative_and_unsafe(self):
        row = self.rows["margin"]
        self.assertIn("No positive projected surplus", row["rationale"])
        self.assertIn("12/100", row["rationale"])
        self.assertEqual(float(row["unallocated_budget_usd"]), 90)

    def test_protection_over_cost(self):
        slots = json.loads(self.rows["limited"]["allocations_json"])
        self.assertEqual(len(slots), 1)
        self.assertEqual(slots[0]["ad_variant_id"], "limited-binding")
        self.assertEqual(slots[0]["allocation_usd"], 35)

    def test_fixture_identity(self):
        with self.assertRaisesRegex(ValueError, "out of order"):
            Replay(EXAMPLE.with_name("labels.jsonl")).review({"request": {"case_id": "wrong"}}, [])

    def test_fixture_flag(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "input.json"
            source.write_text('{"synthetic":false}')
            with self.assertRaisesRegex(ValueError, "synthetic"):
                build(Path(tmp), source)

    def test_sqlite(self):
        with TemporaryDirectory() as tmp, patch.object(evidence, "DATA", Path(tmp)):
            build(Path(tmp))
            self.assertEqual({p.stem for p in Path(tmp).glob("*.sqlite")}, set(evidence.TABLES))
            with evidence.Evidence() as store:
                self.assertEqual(store.db.execute("SELECT count(*) FROM ads").fetchone()[0], 7)
                with self.assertRaises(sqlite3.OperationalError):
                    store.db.execute("DELETE FROM src_ads.ads")
