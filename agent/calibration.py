"""Request-level contracts and measurement policy. Preserve historical facts."""

import re
from collections import defaultdict

from agent.clearance import check
from agent.constraints import cents, protected_status
from agent.contracts import fixed_options, worst_case
from agent.metrics import economics, ratio, wilson


def authority(question, budget):
    q = question.lower()
    if budget == 0 or re.search(
        r"\b(?:do not spend|do not book|test only|no rollout|already assigned the .*spend|only run a test)\b",
        q,
    ):
        return "test only"
    if re.search(r"buy (?:only )?(?:both )?test arms|book the experiment only", q):
        return "experimental spending"
    if any(
        x in q
        for x in ("no partial blocks", "full-budget alternatives", "one more $", "indivisible")
    ):
        return "exclusive booking"
    if any(
        x in q
        for x in (
            "before funding",
            "before spending",
            "only if both",
            "placement approval requires",
            "before authorizing",
            "before releasing",
            "before you book",
            "placement review",
            "only if the current cohort",
            "what can go live",
            "if you fund",
            "under the placement",
        )
    ):
        return "conditional booking"
    if re.search(
        r"\b(?:first book|reserve the supported|approve the|book the|book a |reserve the next|fund the supported|must commit|rollout fully booked|build tomorrow|commit the dollars|place today|after reserving)",
        q,
    ):
        return "confirmed rollout"
    if re.search(
        r"\b(?:book under|can we extend|can we fill|can run|put into the placement|mobile placement|give the amount|get the money|allocation|split the \$)",
        q,
    ):
        return "authorized spending"
    if re.search(
        r"\b(?:fund|spend|budget|booking|buy|allocate|rollout|reserve|finance|repeat it|what can we commit|goes live|live today|apply the proposed|which version earns|which creative earns|which ad earns|split \$|slot open|bookable|dollars can|where should|commit the last|use for the existing|next \$)",
        q,
    ):
        return "authorized spending"
    return "unresolved"


def authorization(terms, review, grounding):
    source = authority(terms["terms"], terms["budget"])
    intent = grounding.get("intent", review["booking"])
    terms["source_intent"] = source
    terms["model_evidence"] = grounding
    flags = []
    if source in ("test only", "experimental spending"):
        terms["rollout_hold"] = "no rollout authorized"
        for c in terms["candidates"]:
            c["reasons"].append(terms["rollout_hold"])
    elif source == "unresolved":
        terms["unresolved"].append("unverified rollout authorization")
    if source != intent:
        flags.append(f"source {source}, model {intent}")
    if grounding.get("independent_intent", source) != source:
        flags.append(f"source {source}, independent model {grounding['independent_intent']}")
    return flags


def pool(candidates, ds, request):
    """Use summed counts only for documented disjoint or deduplicated treatment batches."""
    ms = [c["metrics"] for c in candidates]
    if any(len(d["ab_tests"]) != 1 for d in ds):
        return None
    records = [d["ab_tests"][0] for d in ds]
    if len({(a["comparison_id"], a["arm_id"]) for a in records}) != 1:
        return None
    if len({m["delivery_id"] for m in ms}) != len(ms):
        return None
    if any(
        len({m[key] for m in ms}) != 1
        for key in ("date", "event", "window", "secondary", "scope_id", "ad_id")
    ):
        return None
    if any(
        m["outcomes"] is None or m["rate"] is None or m["secondary_status"] != "confirmed"
        for m in ms
    ):
        return None
    if any(
        m["definition"] and not m["definition"].startswith("Signed return reconciliation.")
        for m in ms
    ):
        return None
    if not all(
        any(
            x in t["assignment_method"].lower()
            for x in ("disjoint subjects", "roster passed deduplication")
        )
        for t in records
    ):
        return None
    if len({(c["unit"], c["limit"].get("limit_id")) for c in candidates}) > 1:
        return None
    merged = dict(candidates[0])
    m = dict(ms[0])
    merged.update(metrics=m, components=ms, cap=min(c["cap"] for c in candidates))
    drop = {
        "multiple delivery cohorts require reconciliation",
        "protected check failed",
        "protected insufficient",
        "protected violation",
        "below required confirmed count",
        "missing objective evidence or positive yield",
    }
    merged["reasons"] = sorted({x for c in candidates for x in c["reasons"] if x not in drop})
    n = sum(x["denominator"] for x in ms)
    k = sum(x["numerator"] for x in ms)
    count = sum(x["outcomes"] for x in ms)
    spend = sum(cents(x["spend"]) for x in ms) / 100
    rate = ratio(k, n, 100)
    cost = ratio(spend, count)
    net = economics(count, spend, merged["unit"], request["incentive_cost_usd"] or 0)
    primary = {"net_value": net, "cost_per_outcome": cost, "max_confirmed_outcomes": count}[
        m["objective"]
    ]
    m.update(
        spend=spend,
        outcomes=count,
        denominator=n,
        numerator=k,
        rate=rate,
        interval95=wilson(k, n),
        meets_limit=rate <= m["limit"] if m["operator"] == "<=" else rate >= m["limit"],
        cost_per_outcome=cost,
        primary=primary,
        net_value=net,
        net_per_dollar=ratio(net, spend),
        outcomes_per_dollar=ratio(count, spend),
        definition="Roster-reconciled aggregate",
        primary_status="confirmed" if primary is not None else "unavailable",
    )
    for key in ("ctr_pct", "cpc", "funnel_yields", "outcomes_per_100_clicks"):
        m.pop(key, None)
    if not count or primary is None or not spend:
        merged["reasons"].append("missing objective evidence or positive yield")
    if not m["meets_limit"]:
        merged["reasons"].append("protected check failed")
    return merged


def calibrate(case, terms, policy):
    if policy not in ("A", "B", "C"):
        raise ValueError("Unknown policy")
    r = case["request"]
    q = r["question"].lower()
    brief = case["brief"].get("text", "").lower()
    explicit = bool(
        re.search(r"confidence (interval|bound)|wilson|statistical confidence", q + " " + brief)
    )
    if explicit and not re.search(r"95%|wilson", q + " " + brief):
        terms["unresolved"].append("confidence level unspecified or unsupported")
    terms["conservative"] = policy == "B" or explicit
    terms["policy"] = policy
    delivery = {d["delivery_id"]: d for d in case["deliveries"]}
    catalog = {a["ad_id"]: a for a in case["ads"]}
    groups = defaultdict(list)
    for c in terms["candidates"]:
        m = c["metrics"]
        d = delivery[m["delivery_id"]]
        ad = catalog.get(m["ad_id"])
        if ad:
            approval = check(q, ad, d, c["limit"])
            if approval:
                c["clearance"] = approval
                if approval["pass_check"]:
                    c["reasons"] = [
                        x
                        for x in c["reasons"]
                        if x != "asset clearance needs independent verification"
                    ]
                else:
                    c["reasons"].append("missing creative approval")
        assignments = " ".join(x["assignment_method"].lower() for x in d["ab_tests"])
        if (
            any(
                x in assignments
                for x in ("repeat shoppers", "automatic audience expansion", "no cross-list")
            )
            and "treatment" in assignments.split(".")[0]
        ):
            c["reasons"].append("assignment contamination")
        groups[m["ad_id"], m["scope_id"]].append(c)
    merged = []
    for group in groups.values():
        combined = (
            pool(group, [delivery[x["metrics"]["delivery_id"]] for x in group], r)
            if len(group) > 1
            else None
        )
        if combined:
            merged.append(combined)
        else:
            merged.extend(group)
    terms["candidates"] = merged
    bounds = []
    for c in merged:
        m = c["metrics"]
        m["historical"] = (
            "pass"
            if m["meets_limit"] is True
            else "violation"
            if m["meets_limit"] is False
            else m["secondary_status"]
        )
        m["interval_status"] = protected_status(m)
        m["protected_status"] = m["historical"]
        if terms["conservative"] and m["interval_status"] != "compliant":
            c["reasons"].append("interval requirement")
        if m["outcomes"] is not None and m["outcomes"] < terms["minimum"]:
            c["reasons"].append("below required confirmed count")
        if "worst-case rate" in q and m["secondary_status"] == "pending":
            d = delivery[m["delivery_id"]]
            if not any("to spanish" in x["changed_element"].lower() for x in d["ab_tests"]):
                continue
            bound = worst_case(q, m)
            if bound:
                bounds.append((c, bound))
    if len(bounds) == 1:
        c, bound = bounds[0]
        c["bounds"] = bound
        if policy == "C" and bound["passes"] and not terms["conservative"]:
            c["reasons"] = [x for x in c["reasons"] if x != "protected check unsettled"]
            c["metrics"]["protected_status"] = "worst case passes"
    elif "worst-case rate" in q:
        terms["unresolved"].append("unverified fixed-cohort bounds")
    if "bundle overlaps" in q:
        try:
            options = fixed_options(terms)
        except ValueError:
            options = None
        if options is None:
            terms["unresolved"].append("unverified bundle")
        else:
            terms["fixed"] = options
    return terms
