"""Observed delivery metrics. No implicit pooling or allocation."""

from datetime import date
from decimal import Decimal
from math import sqrt


def ratio(n, d, scale=1):
    return None if n is None or d is None or d <= 0 else scale * n / d


def wilson(k, n, z=1.95996398454):
    """Approximate binomial interval in percentage points."""
    p = ratio(k, n)
    if p is None:
        return None
    if not 0 <= p <= 1:
        raise ValueError("Not a binomial count")
    center = p + z * z / (2 * n)
    radius = z * sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return [
        max(0, 100 * (center - radius) / (1 + z * z / n)),
        min(100, 100 * (center + radius) / (1 + z * z / n)),
    ]


def economics(count, spend, unit, incentive=0):
    if any(x in (None, "") for x in (count, spend, unit, incentive)):
        return None
    return float(count * (Decimal(str(unit)) - Decimal(str(incentive))) - Decimal(str(spend)))


def segment(row):
    return {
        "retention_pct": ratio(row["playbacks_at_end"], row["playbacks_at_start"], 100),
        "cta_per_100_starts": ratio(row["cta_clicks"], row["playbacks_at_start"], 100),
    }


def latest(records):
    return max(records, key=lambda r: r["reported_on"], default={})


def funnel_yield(outcome, funnel):
    """Require explicit alignment for separately defined reporting windows."""
    description = (funnel.get("measurement_definition") or "").lower()
    if any(word in description for word in ("partial", "first six hours")):
        status = "partial_window"
    elif description and description != (outcome.get("measurement_definition") or "").lower():
        status = "review_definition"
    else:
        value = ratio(outcome.get("count"), funnel["count"], 100)
        return dict(
            report_id=funnel["report_id"],
            per_100=value,
            status="observed" if value is not None else "unavailable",
        )
    return dict(report_id=funnel["report_id"], per_100=None, status=status)


def analyze(case, d, *, unit_value=None):
    if case["peer"] or d not in case["deliveries"]:
        raise ValueError("Requires a client delivery from this case")
    r = case["request"]
    # An operational export can reuse the event label for non-unique submissions.
    outcome = latest(
        [
            row
            for row in d["outcome_reports"]
            if not (row.get("measurement_definition") or "")
            .casefold()
            .startswith("operational dashboard")
        ]
    )
    review = latest(d["secondary_reports"])
    count, spend = outcome.get("count"), d["spend_usd"]
    if (outcome.get("settles_on") or "") > r["as_of"]:
        count = None
    k, n = review.get("numerator"), review.get("denominator")
    partial = False
    if review:
        days = review.get("window_days")
        exposure = date.fromisoformat(d["delivery_date"])
        available = min(date.fromisoformat(review["reported_on"]), date.fromisoformat(r["as_of"]))
        partial = k is not None and (days is None or (available - exposure).days < days)
        if partial or (review.get("settles_on") or "") > r["as_of"]:
            k = None
    rate = ratio(k, n, 100)
    limit = float(r["secondary_limit_pct"])
    op = r["secondary_operator"]
    meets = None if rate is None else {"<=": rate <= limit, ">=": rate >= limit}[op]
    unit = r["outcome_value_usd"] if unit_value is None else unit_value
    net = economics(count, spend, unit, r["incentive_cost_usd"] or 0)
    cost = ratio(spend, count)
    objective = r["objective"]
    primary = {"cost_per_outcome": cost, "max_confirmed_outcomes": count, "net_value": net}[
        objective
    ]
    scope = next(s for s in case["scopes"] if s["scope_id"] == d["scope_id"])
    funnels = {}
    for row in d["reports"]:
        if row["stage"] == "funnel":
            funnels[row["event"]] = row
    return dict(
        case_id=r["case_id"],
        campaign_id=r["campaign_id"],
        ad_id=d["ad_id"],
        scope_id=d["scope_id"],
        delivery_id=d["delivery_id"],
        eligible=bool(scope["eligible"]),
        channel=scope["channel"],
        platform=scope["platform"],
        audience=scope["audience"],
        date=d["delivery_date"],
        as_of=r["as_of"],
        event=r["success_event"],
        definition=outcome.get("measurement_definition"),
        window=review.get("window_days"),
        outcome_id=outcome.get("report_id"),
        secondary_id=review.get("report_id"),
        spend=spend,
        outcomes=count,
        cost_per_outcome=cost,
        net_value=net,
        net_per_dollar=ratio(net, spend),
        outcomes_per_dollar=ratio(count, spend),
        ctr_pct=ratio(d["clicks"], d["impressions"], 100),
        cpc=ratio(spend, d["clicks"]),
        outcomes_per_100_clicks=ratio(count, d["clicks"], 100),
        funnel_yields={key: funnel_yield(outcome, f) for key, f in funnels.items()},
        objective=objective,
        primary=primary,
        primary_status="confirmed"
        if primary is not None
        else ("pending" if outcome and count is None else "unavailable"),
        secondary=r["secondary_metric"],
        rate=rate,
        operator=op,
        limit=limit,
        secondary_status="partial_window"
        if partial
        else "confirmed"
        if rate is not None
        else ("pending" if review and k is None else "unavailable"),
        meets_limit=meets,
        numerator=k,
        denominator=n,
        interval95=wilson(k, n),
    )


def compare(left, right):
    """Right minus left. Descriptive only; no causal or booking inference."""
    keys = (
        "case_id",
        "campaign_id",
        "objective",
        "event",
        "secondary",
        "operator",
        "limit",
        "as_of",
        "window",
        "definition",
        "date",
    )
    issues = [key for key in keys if left[key] != right[key]]
    if left["delivery_id"] == right["delivery_id"]:
        issues.append("same delivery")
    for row in (left, right):
        if (
            not row["eligible"]
            or row["primary"] is None
            or row["rate"] is None
            or row["window"] is None
        ):
            issues.append("ineligible or incomplete")
    if issues:
        return {"status": "insufficient", "issues": issues}
    delta = right["primary"] - left["primary"]
    diff = right["rate"] - left["rate"]
    lo, hi = left["interval95"], right["interval95"]
    return dict(
        status="descriptive",
        primary_delta=delta,
        direction="lower" if left["objective"] == "cost_per_outcome" else "higher",
        secondary_delta_pp=diff,
        passes=[left["meets_limit"], right["meets_limit"]],
        independent_difference95=[
            diff - sqrt((right["rate"] - hi[0]) ** 2 + (lo[1] - left["rate"]) ** 2),
            diff + sqrt((hi[1] - right["rate"]) ** 2 + (left["rate"] - lo[0]) ** 2),
        ],
    )


def comparison_arms(case):
    """Group visible design records without assuming that both arms have settled."""
    groups = {}
    for delivery in case["deliveries"]:
        for design in delivery["ab_tests"]:
            arms = groups.setdefault(design["comparison_id"], {})
            arms.setdefault(design["arm_id"], []).append(
                dict(design=design, metrics=analyze(case, delivery))
            )
    return groups
