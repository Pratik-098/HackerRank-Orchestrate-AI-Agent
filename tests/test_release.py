import json
import unittest

from agent.calibration import authorization
from agent.constraints import interpret
from agent.decision import proposal
from agent.experiments import assess
from agent.feasibility import classify
from agent.output_schema import HEADER, validate
from tests.test_adversarial import REVIEW, fixture
from tests.test_calibration import proposal as decide_fixture


class Release(unittest.TestCase):
    def setUp(self):
        self.case = fixture()
        self.r = self.case["request"]
        self.row = dict.fromkeys(HEADER, "[]")
        self.row.update(
            case_id=self.r["case_id"],
            unallocated_budget_usd="100",
            rationale="Hold.",
            evidence_refs_json='[{"source_id":"ored","detail":"settled orders"}]',
        )

    def test_balance(self):
        validate(self.row, self.r)
        self.row["unallocated_budget_usd"] = "99.99"
        with self.assertRaises(ValueError):
            validate(self.row, self.r)

    def test_abstention(self):
        self.row["evidence_refs_json"] = "[]"
        validate(self.row, self.r, abstain=True)
        self.row["comparisons_json"] = "[{}]"
        with self.assertRaises(ValueError):
            validate(self.row, self.r, abstain=True)

    def test_unknown_citation(self):
        with self.assertRaises(ValueError):
            validate(self.row, self.r, known={"other"})

    def test_duplicate_json(self):
        self.row["evidence_refs_json"] = '[{"source_id":"a","source_id":"b","detail":"ok"}]'
        with self.assertRaises(ValueError):
            validate(self.row, self.r)

    def test_malformed_array(self):
        for value in ("{}", "[1]", "[NaN]"):
            self.row["comparisons_json"] = value
            with self.assertRaises(ValueError):
                validate(self.row, self.r)

    def test_required_metric(self):
        self.row.update(
            allocations_json='[{"scope":{"scope_id":"s"},"ad_variant_id":"a","allocation_usd":20}]',
            unallocated_budget_usd="80",
        )
        with self.assertRaises(ValueError):
            validate(self.row, self.r)

    def test_misreported_threshold(self):
        m = dict(
            name="returns",
            value=12,
            status="confirmed",
            unit="percent",
            operator="<=",
            limit=10,
            meets_limit=True,
        )
        self.row["decision_metrics_json"] = json.dumps(
            [dict(ad_variant_id="a", scope=dict(scope_id="s"), primary=m, secondary=m)]
        )
        with self.assertRaises(ValueError):
            validate(self.row, self.r)

    def test_candidate_citations(self):
        p = decide_fixture(self.case)
        ids = {i["source_id"] for i in p["evidence_refs"]}
        self.assertTrue({"red", "blue", "ored", "oblue", "trial"} <= ids)

    def test_invalid_assignment(self):
        for d in self.case["deliveries"]:
            d["ab_tests"][0].update(delivery_id=d["delivery_id"])
        self.case["deliveries"][0]["ab_tests"][0]["delivery_id"] = "wrong"
        self.assertEqual(classify(assess(self.case)[0]), "invalid")

    def test_pending_trial(self):
        for d in self.case["deliveries"]:
            d["ab_tests"][0].update(delivery_id=d["delivery_id"])
        self.case["deliveries"][0]["secondary_reports"][0]["numerator"] = None
        self.assertEqual(classify(assess(self.case)[0]), "incomplete")

    def test_mutually_exclusive_slots(self):
        self.r["question"] = "Plan an A/B test by February 25."
        note = (
            "Start February 22 and allow two more days after delivery. "
            "Standard costs $31 total, needs 20 assigned users per arm, has 26 available per arm in total, and delivers 10 per arm per day. "
            "Fast costs $23 total, needs 16 per arm, can deliver 16 per arm per day, and has 17 approved unique users per arm. "
            "The slots are mutually exclusive. The start date is day zero."
        )
        self.case["limits"] = [dict(ad_id="red", scope_id="market", reason=note)]
        t = proposal(self.case, REVIEW, 30)
        self.assertEqual(t["selected_slot"], "Fast")
        self.assertFalse(t["options"][0]["fits_deadline"])
        self.case["limits"][0]["reason"] = note.replace("17 approved", "13 approved")
        self.assertEqual(proposal(self.case, REVIEW, 30)["feasibility"], "blocked")

    def test_exclusion(self):
        self.r["question"] = "A/B test slot in town using $12 per arm."
        self.case["scopes"][0]["eligible"] = 0
        self.assertEqual(proposal(self.case, REVIEW, 30)["authorization"], "do not book")

    def test_model_cannot_authorize(self):
        for q in ("Buy only test arms for this comparison.", "Test only. No rollout."):
            self.r["question"] = q
            ts = interpret(self.case, policy="C")
            authorization(ts, REVIEW, dict(intent="authorized spending"))
            self.assertTrue(all("no rollout authorized" in c["reasons"] for c in ts["candidates"]))
