"""Synthetic checks for final record construction and replay."""

import csv
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.evaluate_output import reconcile_metric
from agent.output_schema import HEADER, validate, validate_file
from agent.predictions import abstention, construct, forecast
from tests.test_adversarial import fixture
from tests.test_calibration import proposal


class Predictions(unittest.TestCase):
    def setUp(self):
        self.case = fixture()
        self.r = self.case["request"]
        self.case["scopes"][0].update(language="en", device="desktop", os="web")
        for d in self.case["deliveries"]:
            d["ab_tests"][0]["delivery_id"] = d["delivery_id"]
        self.plan = proposal(self.case)
        self.row = construct(self.case, self.plan)

    def test_headers(self):
        self.assertEqual(list(self.row), HEADER)
        validate(self.row, self.r)

    def test_quoted_round_trip(self):
        with TemporaryDirectory() as root:
            f = Path(root) / "synthetic.csv"
            self.row["rationale"] += ' “Test”, "quotes"\nnext line'
            with f.open("w", encoding="utf8", newline="") as stream:
                w = csv.DictWriter(stream, fieldnames=HEADER)
                w.writeheader()
                w.writerow(self.row)
            self.assertEqual(validate_file(f, {self.r["case_id"]: self.r}), 1)
            with self.assertRaises(ValueError):
                validate_file(f, {"missing": self.r, self.r["case_id"]: self.r})
            with f.open(encoding="utf8", newline="") as stream:
                self.assertEqual(next(csv.DictReader(stream)), self.row)

    def test_block_net(self):
        c = dict(metrics=dict(spend=60, outcomes=7, objective="net_value"), price=10000, unit="14")
        f = forecast(c, dict(block=True, incentive="2"), 0)
        self.assertEqual((f["outcomes"], f["net_value_usd"]), (11, 32))

    def test_pending_forecast(self):
        c = dict(metrics=dict(spend=40, outcomes=None))
        self.assertIsNone(forecast(c, dict(block=False), 20))

    def test_no_spend(self):
        self.assertIsNone(forecast(dict(metrics={}), dict(block=False), 0))

    def test_arms(self):
        e = json.loads(self.row["comparisons_json"])[0]
        self.assertEqual(set(e["arms"]), {"red", "blue"})
        for d in self.case["deliveries"]:
            self.assertIn(d["delivery_id"], e["finding"])
        self.assertEqual(e["primary_significance"], "unknown")

    def test_copy_reference(self):
        refs = {i["source_id"] for i in json.loads(self.row["evidence_refs_json"])}
        for item in json.loads(self.row["creative_recommendations_json"]):
            self.assertIn(item["source_id"], refs)
            self.assertIn(self.case["ads"][0]["ad_copy"], item["reference"])
            self.assertNotIn("sampled frame", item["reference"])

    def test_bad_json(self):
        self.row["decision_metrics_json"] = "["
        with self.assertRaises(ValueError):
            validate(self.row, self.r)

    def test_missing_field(self):
        self.row.pop("comparisons_json")
        with self.assertRaises(ValueError):
            validate(self.row, self.r)

    def test_balance(self):
        self.row["unallocated_budget_usd"] = "25.01"
        with self.assertRaises(ValueError):
            validate(self.row, self.r)

    def test_abstain(self):
        row = abstention(self.r)
        self.assertEqual(row["unallocated_budget_usd"], "100")
        self.assertFalse(any(validate(row, self.r, abstain=True).values()))

    def test_forecast_tamper(self):
        i = next(v for v in json.loads(self.row["decision_metrics_json"]) if v.get("forecast"))
        ids = {v["source_id"] for v in json.loads(self.row["evidence_refs_json"])}
        ds = {v["delivery_id"]: v for v in self.case["deliveries"]}
        reconcile_metric(i, self.r, ds, ids)
        i["forecast"]["outcomes"] += 1
        with self.assertRaises((ValueError, AssertionError, RuntimeError)):
            reconcile_metric(i, self.r, ds, ids)
