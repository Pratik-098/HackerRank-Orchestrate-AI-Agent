"""Screen optional future tests. Never commit additional rollout funds."""

import re
from datetime import datetime, timedelta
from math import ceil

from agent.constraints import cents


def check_slots(t, case, text):
    r = case["request"]
    if t["status"] == "deferred":
        return t
    if "slots are mutually exclusive" in text and "two more days after delivery" in text:
        t.update(status="proposed", options=[])

        def day(value):
            return datetime.strptime(value + " " + r["as_of"][:4], "%B %d %Y").date()

        start = re.search(r"Start ([A-Z][a-z]+ \d+)", text)
        due = re.search(r"(?:by |the )([A-Z][a-z]+ \d+)", r["question"])
        for name, price, n, terms in re.findall(
            r"(\w+) costs \$(\d+) total, needs (\d+) ([^.]+)", text
        ):
            daily = re.search(r"(?:deliver|delivers) (\d+) per arm per day", terms)
            cap = re.search(r"has (\d+) (?:available|approved unique users) per arm", terms)
            if not (start and due and daily and cap and int(daily[1])):
                continue
            finish = day(start[1]) + timedelta(days=ceil(int(n) / int(daily[1])) + 2)
            t["options"].append(
                dict(
                    slot=name,
                    sample_per_arm=int(n),
                    available_per_arm=int(cap[1]),
                    estimated_cost_usd=int(price),
                    fits_budget=cents(price) <= cents(t["available_for_test_usd"]),
                    fits_roster=int(n) <= int(cap[1]),
                    result_date=finish.isoformat(),
                    deadline=day(due[1]).isoformat(),
                    fits_deadline=finish <= day(due[1]),
                )
            )
        if len(t["options"]) == 2:
            feasible = [
                o
                for o in t["options"]
                if all(o[k] for k in ("fits_budget", "fits_roster", "fits_deadline"))
            ]
            t["selected_slot"] = None
            if feasible:
                best = max(feasible, key=lambda o: o["sample_per_arm"])
                t.update(best, selected_slot=best["slot"], timing="delivery plus two review days")
                t.pop("cost_review", None)
    if "fits_deadline" in t:
        t["status"] = "proposed"
    if t["status"] == "proposed":
        targets = set()
        allowed = {s["scope_id"] for s in case["scopes"] if s["eligible"]}
        active = {(l["scope_id"], l["ad_id"]): l for l in case["limits"]}
        for (scope, ad), l in active.items():
            if "start date is day zero" in l["reason"].lower():
                targets.add(scope)
                t["quote_id"] = l.get("limit_id")
                t["base_ad"] = ad
        for s in case["scopes"]:
            if (
                s.get("region")
                and "test slot in " + s["region"].lower() + " using" in r["question"].lower()
            ):
                targets.add(s["scope_id"])
        t["target_scopes"] = sorted(targets)
        if targets - allowed:
            t.update(feasibility="blocked", authorization="do not book")
            return t
        if any(t.get(k) is False for k in ("fits_budget", "fits_deadline", "fits_roster")) or (
            "options" in t and not t.get("selected_slot")
        ):
            t["feasibility"] = "blocked"
            t["authorization"] = "do not book"
        elif t.get("fits_budget") and len(targets) == 1:
            t["feasibility"] = "passes stated numeric checks"
        else:
            t["feasibility"] = "requires evidence"
    return t


def classify(e):
    records = [x for group in e["arms"].values() for x in group]
    ms = [x["metrics"] for x in records]
    methods = [x["design"]["assignment_method"].lower() for x in records]
    if (
        len(e["arms"]) != 2
        or len({m["delivery_id"] for m in ms}) != len(ms)
        or any(
            x["design"]["delivery_id"] != x["metrics"]["delivery_id"]
            or x["design"]["comparison_id"] != e["comparison_id"]
            or x["design"]["arm_id"] != arm
            for arm, rows in e["arms"].items()
            for x in rows
        )
    ):
        return "invalid"
    if any(
        re.search("repeat shoppers|automatic audience expansion|no cross-list|contaminated", s)
        for s in methods
    ):
        return "invalid"
    if any(m["primary_status"] != "confirmed" or m["secondary_status"] != "confirmed" for m in ms):
        return "incomplete"
    issues = set(e["issues"])
    if all(
        "eligibility was established before randomization" in s
        and "mutually exclusive arms" in s
        and m["delivery_id"] in s
        for s, m in zip(methods, ms)
    ):
        issues.discard("random assignment unverified")
    if issues or any(not m["eligible"] or not m["denominator"] or not m["window"] for m in ms):
        return "requires evidence"
    return "completed"
