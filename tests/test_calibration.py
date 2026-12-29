"""Independent fictional authorizations and contract counterexamples."""

import itertools
import random
import unittest
from unittest.mock import Mock

from agent.calibration import pool
from agent.constraints import interpret
from agent.contracts import feasible_sets, worst_case
from agent.decision import decide
from agent.optimizer import optimize, validate
from tests.test_adversarial import REVIEW, fixture


def proposal(case, policy="C", booking="flexible"):
    store = Mock()
    store.case.return_value = case
    llm = Mock()
    llm.review.return_value = dict(REVIEW, booking=booking)
    return decide(store, case["request"], llm, policy=policy)


class Calibration(unittest.TestCase):
    def setUp(self):
        self.case = fixture()
        self.r = self.case["request"]

    def test_intervals(self):
        for d in self.case["deliveries"]:
            d["secondary_reports"][0].update(numerator=1, denominator=10)
        for policy in ("A", "C"):
            self.assertTrue(proposal(self.case, policy)["allocations"])
        self.assertFalse(proposal(self.case, "B")["allocations"])
        self.r["question"] = (
            "Book a campaign only with the full 95% Wilson confidence interval below the cap."
        )
        self.assertFalse(proposal(self.case)["allocations"])

    def test_no_exception_for_violation(self):
        for d in self.case["deliveries"]:
            d["secondary_reports"][0].update(numerator=12, denominator=100)
        for policy in "ABC":
            self.assertFalse(proposal(self.case, policy)["allocations"])

    def test_pending(self):
        for d in self.case["deliveries"]:
            d["outcome_reports"][0]["count"] = None
        self.assertFalse(proposal(self.case)["allocations"])

    def test_reject_semantic_veto(self):
        self.r["question"] = (
            "First book the supported rollout. Consider a future experiment with the balance."
        )
        result = proposal(self.case, booking="test only")
        self.assertTrue(result["allocations"])
        self.assertTrue(result["flags"])

    def test_ambiguous(self):
        self.r["question"] = "Is this attractive?"
        self.assertEqual(proposal(self.case)["status"], "review_required")
        self.r["question"] = "Test only. Do not book."
        self.assertFalse(proposal(self.case)["allocations"])

    def test_unsupported_asset(self):
        self.r["question"] = (
            "Placement approval requires the shipped creative to use a verified feature."
        )
        self.assertFalse(proposal(self.case)["allocations"])

    def test_exhaustive_contracts(self):
        rng = random.Random(454)
        for _ in range(100):
            terms = dict(budget=rng.randint(1, 12), protected=("bad", "<=", 25))
            options = []
            for names in (["a"], ["b"], ["c"], ["a", "b"], ["b", "c"]):
                options.append(
                    [
                        dict(
                            scope=k,
                            ad=k,
                            cost=rng.randint(1, 6),
                            count=rng.randint(1, 6),
                            n=4,
                            bad=rng.randint(0, 2),
                            cap=5,
                        )
                        for k in names
                    ]
                )
            observed = max((x["outcomes"] for x in feasible_sets(options, terms, 50)), default=0)
            best = 0
            for mask in itertools.product((0, 1), repeat=len(options)):
                lines = [x for take, g in zip(mask, options) if take for x in g]
                if len(set(x["scope"] for x in lines)) < len(lines):
                    continue
                if (
                    any(x["cost"] > 5 for x in lines)
                    or sum(x["cost"] for x in lines) > terms["budget"]
                ):
                    continue
                if sum(x["bad"] for x in lines) > len(lines):
                    continue
                best = max(best, sum(x["count"] for x in lines))
            self.assertEqual(observed, best)

    def test_worst_case(self):
        text = (
            "Fixed 100-record cohort, at most one misroute each. The denominator stays 100. "
            "Handoff records 0 misroutes among the 98 adjudicated."
        )
        m = dict(denominator=100, operator="<=", limit=2)
        self.assertTrue(worst_case(text, m)["passes"])
        self.assertFalse(worst_case(text.replace("0 misroutes", "1 misroutes"), m)["passes"])
        self.assertIsNone(worst_case(text, dict(m, denominator=101)))

    def test_shared(self):
        t = interpret(self.case, policy="C")
        t["shared"] = dict(ads=["red", "blue"], cents=2500)
        alloc = optimize(t)
        self.assertEqual(sum(x["allocation_usd"] for x in alloc), 25)
        with self.assertRaises(ValueError):
            validate(t, [dict(alloc[0], allocation_usd=26)], 74)

    def test_signed_terms_second_price_and_cutoff(self):
        from agent.constraints import unit_price

        self.r["question"] = (
            "Signed contribution terms published and effective on 2026-01-01 are "
            "$18 per qualifying order for ad_7 and $24.50 for ad_8. "
            "Signed contribution terms published and effective on 2026-02-15 are "
            "$15 per qualifying order for ad_7 and $2 for ad_8."
        )
        self.assertEqual(unit_price(self.r, dict(ad_id="ad_8", limits=[])), "24.50")

    def test_observed_or_upper_bound(self):
        self.r.update(
            secondary_limit_pct="2",
            question="Book a campaign. Spanish worst-case rate. "
            "Fixed 100-record cohort. At most one misroute each. The denominator stays 100. "
            "Handoff records 0 misroutes among the 98 adjudicated.",
        )
        self.case["brief"]["limit_pct"] = 2
        d = self.case["deliveries"][1]
        d["ab_tests"][0]["changed_element"] = "English to Spanish"
        d["secondary_reports"][0].update(denominator=100, numerator=None)
        self.assertEqual(proposal(self.case, "A")["allocations"][0]["ad_variant_id"], "red")
        self.assertEqual(proposal(self.case, "C")["allocations"][0]["ad_variant_id"], "blue")
        self.r["question"] = self.r["question"].replace("0 misroutes", "1 misroutes")
        self.assertEqual(proposal(self.case, "C")["allocations"][0]["ad_variant_id"], "red")

    def test_pool_only_reconciled(self):
        t = interpret(self.case, policy="C")
        ds = self.case["deliveries"]
        ds[1]["ab_tests"][0]["arm_id"] = ds[0]["ab_tests"][0]["arm_id"]
        t["candidates"][1]["metrics"]["ad_id"] = "red"
        self.assertIsNone(pool(t["candidates"], ds, self.r))
        for d in ds:
            d["ab_tests"][0]["assignment_method"] = "Roster passed deduplication"
        merged = pool(t["candidates"], ds, self.r)["metrics"]
        self.assertEqual(
            (merged["outcomes"], merged["denominator"], merged["spend"]), (21, 400, 100)
        )
        t["candidates"][0]["metrics"]["window"] = 14
        self.assertIsNone(pool(t["candidates"], ds, self.r))
