"""Fixed alternatives with mutually exclusive placement rights and projected checks."""

import re
from decimal import Decimal
from itertools import combinations

from agent.constraints import cents


def worst_case(question, review):
    match = re.search(
        r"fixed (\d+)-\w+ cohort.*?denominator stays (\d+).*?records (\d+) \w+ among the (\d+) adjudicated",
        question,
        re.I,
    )
    if not match or "at most one" not in question.lower():
        return None
    n, total, k, done = map(int, match.groups())
    if not (
        total == n == review["denominator"]
        and 0 <= k <= done <= n
        and n > 0
        and review["operator"] == "<="
    ):
        return None
    allowed = int(Decimal(str(review["limit"])) * n / 100)
    return dict(
        known=k,
        total=n,
        reviewed=done,
        unresolved=n - done,
        best_pct=100 * k / n,
        worst_pct=100 * (k + n - done) / n,
        additional_tolerated=max(0, allowed - k),
        passes=k + n - done <= allowed,
    )


def feasible_sets(options, terms, market_limit=None):
    """Enumerate whole purchases. No placement can be sold twice."""
    threshold = Decimal(str(terms["protected"][2]))
    for count in range(1, len(options) + 1):
        for subset in combinations(options, count):
            lines = [line for option in subset for line in option]
            if len({l["scope"] for l in lines}) != len(lines):
                continue
            cost = sum(x["cost"] for x in lines)
            if cost > terms["budget"] or any(x["cost"] <= 0 or x["cost"] > x["cap"] for x in lines):
                continue
            pool = terms.get("shared")
            if pool and sum(x["cost"] for x in lines if x["ad"] in pool["ads"]) > pool["cents"]:
                continue
            events = sum(x["bad"] for x in lines)
            base = sum(x["n"] for x in lines)
            if (
                any(x["n"] <= 0 or not 0 <= x["bad"] <= x["n"] for x in lines)
                or 100 * events > threshold * base
            ):
                continue
            if market_limit is not None and any(
                100 * x["bad"] > market_limit * x["n"] for x in lines
            ):
                continue
            yield dict(
                lines=lines,
                cost=cost,
                outcomes=sum(x["count"] for x in lines),
                numerator=events,
                denominator=base,
                rate=100 * events / base,
            )


def fixed_options(terms):
    q = terms["terms"].lower()
    if not all(
        t in q
        for t in (
            "signed media plan",
            "bundle overlaps",
            "combined projected",
            "cannot be prorated",
        )
    ):
        return None
    if terms["objective"] != "max_confirmed_outcomes" or terms["protected"][1] != "<=":
        return None
    local = re.search(r"(\d+(?:\.\d+)?)% \w+ cap in every funded market", q)
    if not local and "account-wide" not in q:
        return None
    market = Decimal(local[1]) if local else None
    parsed = re.findall(
        r"spend \$([\d.]+) on (ad_\d+) in (\w+) for (\d+) qualifying \w+ from (\d+) \w+ with (\d+) expected",
        q,
    )
    bundle = re.search(
        r"bundle: spend \$(\d+(?:\.\d+)?) on (\w+) (ad_\d+) for (\d+) qualifying \w+ and \$(\d+(?:\.\d+)?) on (\w+) (ad_\d+) for (\d+)",
        q,
    )
    risk = re.findall(r"(\d+)(?: uninstalls?)? from (\d+) (\w+) installs", q)
    if len(parsed) != 2 or not bundle or len(risk) != 2:
        return None

    def line(ad, region, usd, n, bad, outcomes):
        matched = [
            c
            for c in terms["candidates"]
            if c["metrics"]["ad_id"] == ad and c["scope"] and c["scope"]["region"].lower() == region
        ]
        if len(matched) != 1:
            raise ValueError("unverified fixed placement")
        c = matched[0]
        return dict(
            ad=ad,
            scope=c["metrics"]["scope_id"],
            cost=cents(usd),
            count=int(outcomes),
            bad=int(bad),
            n=int(n),
            cap=c["cap"] if not c["reasons"] else 0,
        )

    options = [[line(ad, region, cost, n, k, orders)] for cost, ad, region, orders, n, k in parsed]
    combined = []
    for start in (1, 5):
        cost, region, ad, orders = bundle.groups()[start - 1 : start + 3]
        pair = [(n, k) for k, n, name in risk if name == region]
        if len(pair) != 1:
            return None
        combined.append(line(ad, region, cost, *pair[0], orders))
    if {(x["ad"], x["scope"]) for x in combined} != {(x[0]["ad"], x[0]["scope"]) for x in options}:
        return None
    options.append(combined)
    return dict(
        options=options,
        market_limit=float(market) if market is not None else None,
        feasible=list(feasible_sets(options, terms, market)),
    )


def as_allocations(selection):
    return [
        dict(ad_variant_id=x["ad"], scope=dict(scope_id=x["scope"]), allocation_usd=x["cost"] / 100)
        for x in selection["lines"]
    ]
