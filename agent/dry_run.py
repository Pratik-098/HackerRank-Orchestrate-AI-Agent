"""Independent financial checks against raw reports."""

import re
from collections import Counter
from datetime import date
from decimal import Decimal
from math import sqrt

D = lambda value: Decimal(str(value))


def require(ok, label):
    if not ok:
        raise ValueError(label)


def as_money(value):
    amount = D(value)
    require(
        amount.is_finite() and amount >= 0 and amount == amount.quantize(Decimal(".01")),
        "invalid USD",
    )
    return amount


def independent_check(case, plan):
    """Read the visible raw histories independently of decision terms and metric objects."""
    r = case["request"]
    budget = as_money(r["budget_usd"])
    balance = as_money(plan["unallocated_budget_usd"])
    spent = Counter()
    by_ad = Counter()
    pairs = set()
    cutoff = r["as_of"]
    q = r["question"].lower()
    block = any(
        x in q for x in ("no partial", "indivisible", "full-budget alternatives", "one more $")
    )
    if block:
        require(len(plan["allocations"]) <= 1, "exclusive booking")
    for alloc in plan["allocations"]:
        sid = alloc["scope"]["scope_id"]
        aid = alloc["ad_variant_id"]
        require((sid, aid) not in pairs, "duplicate")
        pairs.add((sid, aid))
        amount = as_money(alloc["allocation_usd"])
        require(amount > 0, "zero spend")
        spent[sid] += amount
        by_ad[aid] += amount
        scopes = [
            s
            for s in case["scopes"]
            if s["scope_id"] == sid and s["eligible"] == 1 and s["case_id"] == r["case_id"]
        ]
        require(len(scopes) == 1, "scope")
        cap = scopes[0]["max_spend_usd"]
        require(cap is None or spent[sid] <= D(cap), "scope cap")
        require(
            any(
                a["ad_id"] == aid
                and a["ad_source"] == "campaign"
                and a["campaign_id"] == r["campaign_id"]
                for a in case["ads"]
            ),
            "catalog",
        )
        candidates = [
            d
            for d in case["deliveries"]
            if d["scope_id"] == sid and d["ad_id"] == aid and d["delivery_date"] <= cutoff
        ]
        require(bool(candidates), "missing delivery")
        grouped = len(candidates) > 1
        if grouped:
            require(all(len(part["ab_tests"]) == 1 for part in candidates), "missing design")
            design = [part["ab_tests"][0] for part in candidates]
            require(
                len({(x["comparison_id"], x["arm_id"]) for x in design}) == 1
                and all(
                    re.search("disjoint subjects|passed deduplication", x["assignment_method"])
                    for x in design
                ),
                "invalid pooling",
            )
        d = candidates[0]
        reports = [
            x
            for x in d["reports"]
            if x["stage"] == "outcome"
            and x["event"] == r["success_event"]
            and x["reported_on"] <= cutoff
            and "operational dashboard" not in (x["measurement_definition"] or "").lower()
        ]
        protected = [
            x
            for x in d["secondary_history"]
            if x["metric"] == r["secondary_metric"] and x["reported_on"] <= cutoff
        ]
        outcome = max(reports, key=lambda x: x["reported_on"])
        sec = max(protected, key=lambda x: x["reported_on"])
        if grouped:
            outcome = outcome.copy()
            sec = sec.copy()
            for part in candidates[1:]:
                extra = part["outcome_reports"][-1]
                guard = part["secondary_reports"][-1]
                require(
                    guard["window_days"] == sec["window_days"]
                    and part["delivery_date"] == d["delivery_date"]
                    and max(extra["reported_on"], guard["reported_on"]) <= cutoff,
                    "different period",
                )
                outcome["count"] += extra["count"]
                sec["numerator"] += guard["numerator"]
                sec["denominator"] += guard["denominator"]
                require(
                    any(
                        {part["delivery_id"], extra["report_id"], guard["report_id"]}
                        <= set(x["sources"])
                        for x in plan["rationale"]
                    ),
                    "missing component citation",
                )
        require((outcome.get("settles_on") or "") <= cutoff, "unsettled primary")
        n, k = sec["denominator"], sec["numerator"]
        bounded = False
        if k is None and "worst-case rate" in q and plan["constraints"].get("policy") == "C":
            handoff = re.search(r"records (\d+) misroutes among the (\d+) adjudicated", q)
            require(
                handoff and f"denominator stays {n}" in q and "at most one misroute" in q,
                "unverified bounds",
            )
            k = int(handoff[1]) + n - int(handoff[2])
            bounded = True
        require(
            n
            and k is not None
            and 0 <= k <= n
            and (bounded or (sec["settles_on"] or "") <= cutoff),
            "unsettled",
        )
        require(
            0
            < sec["window_days"]
            <= (
                date.fromisoformat(sec["reported_on"]) - date.fromisoformat(d["delivery_date"])
            ).days,
            "window",
        )
        # Wilson interval inversion using the score inequality at the policy limit.
        p = float(r["secondary_limit_pct"]) / 100
        distance = (p - k / n) if r["secondary_operator"] == "<=" else (k / n - p)
        require(distance + 1e-12 >= 0, "observed limit")
        if plan["constraints"]["conservative"]:
            require(
                distance + 1e-12 >= 1.95996398454 * sqrt(p * (1 - p) / n), "protected uncertainty"
            )
        count = outcome["count"]
        require(count and count > 0 and d["spend_usd"] > 0, "outcome")
        minimum = re.findall(r"at least (\d+) confirmed outcomes", q)
        require(all(count >= int(x) for x in minimum), "minimum")
        checks = [
            x
            for x in case["limits"]
            if x["scope_id"] == sid
            and x["ad_id"] == aid
            and max(x["reported_on"], x["effective_on"]) <= cutoff
        ]
        limit = max(checks, key=lambda x: (x["effective_on"], x["reported_on"]), default={})
        if limit:
            require(amount <= D(limit["max_spend_usd"]), "ad cap")
            if limit["remaining_capacity"] is not None:
                require(
                    amount * count <= D(d["spend_usd"]) * limit["remaining_capacity"], "capacity"
                )
        observed = sum(D(part["spend_usd"]) for part in candidates)
        if block:
            price = re.search(r"\$([\d.]+) (?:booking|total)", limit.get("reason", ""))
            if not price:
                price = re.search(r"one more \$([\d.]+) block", q)
            require(price and D(price[1]) == amount, "booking quote")
            count = int(amount * count // observed)
            require(count > 0, "empty projection")
            observed = amount
        if r["objective"] == "net_value":
            unit = r["outcome_value_usd"]
            if not unit:
                price = re.search(
                    r"contribution is \$([\d.]+)", limit.get("reason", ""), flags=re.I
                )
                if not price:
                    price = re.search(
                        r"\$([\d.]+)(?: per qualifying \w+)? for " + re.escape(aid) + r"\b", q
                    )
                    require(
                        "signed contribution" in q
                        and any(
                            day <= cutoff
                            for day in re.findall(r"effective on (\d{4}-\d\d-\d\d)", q)
                        ),
                        "unconfirmed price",
                    )
                require(price, "missing signed terms")
                unit = price[1]
            require(
                count * (D(unit) - D(r["incentive_cost_usd"] or 0)) > observed, "nonpositive margin"
            )
        require(
            any(
                {d["delivery_id"], sec["report_id"], outcome["report_id"]} <= set(x["sources"])
                for x in plan["rationale"]
            ),
            "citation",
        )
    if "shared cap" in q and pairs:
        names = re.search(r"covers (ad_\d+) and (ad_\d+) together", q)
        history = [
            (day, D(price))
            for day, price in re.findall(
                r"effective on ([0-9-]+) (?:was|is) \$([0-9]+(?:\.[0-9]+)?)", q
            )
            if day <= cutoff
        ]
        require(
            names and history and sum(by_ad[x] for x in names.groups()) <= max(history)[1],
            "shared cap",
        )
    require(sum(spent.values()) + balance == budget, "reconciliation")
