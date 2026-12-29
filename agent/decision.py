"""Inspect one decision as JSON. No submission side effects."""

import re
from datetime import date, datetime, timedelta
from itertools import combinations
from math import ceil

from agent.calibration import authorization
from agent.constraints import cents, interpret
from agent.evidence import RestrictedCampaign
from agent.experiments import assess
from agent.metrics import analyze, segment
from agent.optimizer import optimize, validate
from agent.reasoning import inspect_media, review_schema
from agent.reasoning import validate as validate_review
from agent.support import citations, test_requested


def apply_review(terms, review):
    q = terms["terms"].lower()
    flags = []
    if review["booking"] == "unclear":
        terms["unresolved"].append("semantic review requires clarification")
    if review["booking"] == "test only":
        if not terms["budget"] or any(
            x in q for x in ("no rollout", "test only", "do not book", "already assigned")
        ):
            terms["unresolved"].append("no rollout authorized")
        elif not any(
            x in q for x in ("approve", "book", "reserve", "allocate", "fund", "spend", "buy")
        ):
            terms["unresolved"].append("ambiguous rollout authorization")
        else:
            flags.append("Model test-only label contradicted by booking language")
    if review["booking"] == "indivisible" and not terms["block"]:
        terms["unresolved"].append("unverified exclusive booking")
    if review["conflict"] != "none":
        terms["candidates"][int(review["conflict"])]["reasons"].append(
            "model flagged semantic conflict"
        )
    return flags


def proposal(case, review, unused):
    r = case["request"]
    active = {(l["scope_id"], l["ad_id"]): l["reason"] for l in case["limits"]}
    text = r["question"] + " " + " ".join(dict.fromkeys(active.values()))
    factor = review["factor"]
    if factor == "verification wording" and not re.search(
        "verif|first output|starter tests", text, re.I
    ):
        factor = "headline"
    if factor == "opening" and not any(
        asset["kind"] == "video" for ad in case["ads"] for asset in ad["media"]
    ):
        factor = "headline"
    if "opening" in r["question"].lower():
        factor = "opening"
    if "framing" in r["question"].lower():
        factor = "framing"
    if "starter tests" in r["question"].lower() or "verification-message" in r["question"].lower():
        factor = "verification wording"
    target = "reduce" if r["objective"] == "cost_per_outcome" else "increase"
    result = dict(
        status="proposed",
        comparison_id=None,
        arms=["current", "revised " + factor],
        varied=[factor],
        held_fixed=[
            "audience",
            "placement",
            "spend",
            "offer",
            "attribution window",
            "all other creative elements",
        ],
        decision_rule=f"Randomize and wait for both arms to settle. Switch only with adequate evidence to "
        f"{target} {r['objective']} for {r['success_event']} and keep "
        f"{r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}%.",
        available_for_test_usd=unused,
        authorization="design only",
    )
    prices = set(
        re.findall(
            r"\$(\d+(?:\.\d+)?)(?: of media)?(?:-| )(?:for each|per|each)[ -]arm", text, re.I
        )
    )
    fees = set(re.findall(r"(?:setup|fee)(?: is| of)? \$(\d+(?:\.\d+)?)", text, re.I))
    fees.update(re.findall(r"\$(\d+(?:\.\d+)?) (?:setup|one-time) fee", text, re.I))
    unknown_fee = (
        re.search(r"(?:fee|setup)", text, re.I) and not fees and "no setup" not in text.lower()
    )
    if len(prices) == 1 and len(fees) <= 1 and not unknown_fee:
        fee = cents(next(iter(fees), "0"))
        total = 2 * cents(next(iter(prices))) + fee
        result.update(
            estimated_cost_usd=total / 100,
            fits_budget=total <= cents(unused),
            headroom_usd=(cents(unused) - total) / 100,
            affordable_per_arm_usd=max(0, cents(unused) - fee) // 2 / 100,
        )
    elif "arm" in text.lower():
        result["cost_review"] = "price or fee not established"
    result["timing"] = "unverified, do not schedule"
    slot = re.search(r"(?:slot is|begins) (\d{4}-\d\d-\d\d|[A-Z][a-z]+ \d{1,2})", text)
    deadline = re.search(r"(?:by |on |the )([A-Z][a-z]+ \d{1,2})\b", r["question"])
    quota = re.search(r"(?:book|takes) (\d+) (?:unique|distinct) eligible", text)
    daily = re.search(r"(\d+) (?:assigned )?per arm (?:per|each) day", text)
    roster = re.search(r"(\d+) available per arm", text)
    if (
        slot
        and deadline
        and quota
        and daily
        and int(daily[1]) > 0
        and roster
        and "Allow two days after delivery" in text
    ):

        def parse_date(value):
            if value[0].isdigit():
                return date.fromisoformat(value)
            return datetime.strptime(value + " " + r["as_of"][:4], "%B %d %Y").date()

        start, due = parse_date(slot[1]), parse_date(deadline[1])
        n = int(quota[1])
        result_day = start + timedelta(days=ceil(n / int(daily[1])) + 2)
        result.update(
            timing="delivery plus two review days",
            sample_per_arm=n,
            fits_roster=n <= int(roster[1]),
            result_date=result_day.isoformat(),
            fits_deadline=result_day <= due,
            deadline=due.isoformat(),
        )
    if re.search(
        r"only if (?:the )?(?:current )?cohort has (?:a )?settled count of (?:zero|0)\b",
        r["question"],
        re.I,
    ):
        targets = set(re.findall(r"ad_\d+", r["question"]))
        matches = [analyze(case, d) for d in case["deliveries"] if d["ad_id"] in targets]
        if len(matches) != 1 or matches[0]["outcomes"] != 0:
            result.update(status="deferred", authorization="settled zero not established")
    if result["status"] == "proposed" and not test_requested(r["question"]):
        result["status"] = "not requested"
    from agent.feasibility import check_slots

    return check_slots(result, case, text)


def creatives(case, selected, model, vision, test):
    ids = {a["ad_variant_id"] for a in selected}
    ids.update(
        d["ad_id"] for d in case["deliveries"] if d["ab_tests"] or d["video_segment_metrics"]
    )
    if not ids:
        ids.update(d["ad_id"] for d in case["deliveries"])
    ads = [a for a in case["ads"] if a["ad_id"] in ids]
    observed = []
    for ad in ads:
        observations = inspect_media(model, ad) if vision else []
        observed.append(
            dict(
                ad_id=ad["ad_id"],
                copy=ad["ad_copy"],
                cta=ad["cta"],
                assets=ad["media"],
                visual_hypotheses=observations,
            )
        )
    changes = [
        dict(
            ads=[a["ad_id"], b["ad_id"]],
            changed_fields=[k for k in ("ad_copy", "cta", "media_path") if a[k] != b[k]],
        )
        for a, b in combinations(ads, 2)
    ]
    segments = [
        dict(ad_id=d["ad_id"], **s, **segment(s))
        for d in case["deliveries"]
        for s in d["video_segment_metrics"]
    ]
    factor = test["varied"][0]
    suggestions = {
        "headline": "Lead with the qualifying action instead of a broad benefit.",
        "call to action": "Test a CTA naming the next qualifying step.",
        "verification wording": "Test one line asking users to verify the first output.",
        "framing": "Test a tighter crop of the same subject with unchanged copy.",
        "offer wording": "Test a shorter description of the same approved offer.",
        "opening": "Test an earlier demonstration of the qualifying action.",
    }
    recommendation = suggestions.get(factor, "Test " + factor + ".")
    options = [s for s in segments if s["segment_start_ms"] and s["cta_per_100_starts"] is not None]
    if factor == "opening" and options:
        s = max(options, key=lambda x: x["cta_per_100_starts"])
        recommendation = (
            f"Review {s['ad_id']} at {s['segment_start_ms']}–{s['segment_end_ms']} ms "
            f"as a possible opener ({s['segment_report_id']}). Engagement is exploratory."
        )
    if test["status"] == "deferred":
        recommendation = "Wait for the specified cohort to settle before designing an edit."
    references = []
    for item in observed:
        if factor == "opening" and not any(a["kind"] == "video" for a in item["assets"]):
            continue
        literal = item["cta"] if factor == "call to action" else item["copy"]
        references.append(
            dict(
                ad_variant_id=item["ad_id"],
                element=factor,
                original=literal,
                source_paths=[a["path"] for a in item["assets"]],
            )
        )
    return dict(
        observations=observed,
        differences=changes,
        engagement=segments,
        hypothesis=recommendation,
        references=references,
        audio="not inspected",
    )


def decide(store, request, model, vision=False, *, policy="C", supplied=None):
    base = dict(
        case_id=request["case_id"],
        allocations=[],
        unallocated_budget_usd=float(request["budget_usd"]),
    )
    try:
        case = store.case(request)
    except RestrictedCampaign:
        return dict(
            base, status="unsupported", rationale="Age-restricted request. No recommendation."
        )
    except (KeyError, PermissionError, FileNotFoundError) as exc:
        return dict(
            base, status="review_required", rationale="Missing evidence: " + type(exc).__name__
        )
    terms = interpret(case, policy=policy)
    references = store.references(request) if "delivery_" in request["question"] else {}
    experiments = assess(case)
    reviewed = {
        row["metrics"]["delivery_id"]
        for x in experiments
        if not x["issues"]
        for arm in x["arms"].values()
        for row in arm
    }
    for candidate in terms["candidates"]:
        candidate["reviewed"] = candidate["metrics"]["delivery_id"] in reviewed
    try:
        if supplied is None:
            review = model.review(case, [analyze(case, d) for d in case["deliveries"]])
            grounding = getattr(model, "last", {})
        else:
            review, grounding = supplied
        validate_review(review, review_schema(len(case["deliveries"])))
    except (RuntimeError, ValueError, KeyError, TypeError, OSError) as exc:
        terms["unresolved"].append(str(exc))
        return dict(
            base,
            status="review_required",
            constraints=terms,
            experiments=experiments,
            rationale="Semantic review unavailable. Hold spending.",
        )
    if policy:
        flags = authorization(terms, review, grounding if isinstance(grounding, dict) else {})
        for trial in experiments:
            trial["pooled"] = []
            for c in terms["candidates"]:
                if not c.get("components"):
                    continue
                ids = {m["delivery_id"] for m in c["components"]}
                for arm, rows in trial["arms"].items():
                    if {x["metrics"]["delivery_id"] for x in rows} == ids:
                        trial["pooled"].append(
                            dict(arm_id=arm, delivery_ids=sorted(ids), metrics=c["metrics"])
                        )
                        trial["issues"] = [
                            x for x in trial["issues"] if not x.startswith("multi-delivery")
                        ]
    else:
        flags = apply_review(terms, review)
    allocations = optimize(terms)
    unused = (terms["budget"] - sum(cents(a["allocation_usd"]) for a in allocations)) / 100
    validate(terms, allocations, unused)
    explanations = []
    for a in allocations:
        c = next(
            x
            for x in terms["candidates"]
            if x["metrics"]["scope_id"] == a["scope"]["scope_id"]
            and x["metrics"]["ad_id"] == a["ad_variant_id"]
        )
        m = c["metrics"]
        explanation = (
            f"Allocate ${a['allocation_usd']:.2f} to {m['ad_id']} in {m['scope_id']}. "
            f"{m['outcomes']} qualifying outcomes on ${m['spend']:.2f} gave {m['objective']} "
            f"{m['primary']:.3f}. "
        )
        if c.get("bounds"):
            bound = c["bounds"]
            explanation += f"Pending cohort. Range {bound['best_pct']}–{bound['worst_pct']}%, ceiling {m['limit']}%."
        else:
            explanation += (
                f"{m['secondary']} {m['numerator']}/{m['denominator']} "
                f"({m['rate']:.2f}%) historically meets {m['operator']} {m['limit']}%. "
                f"Protected interval {m['interval95'][0]:.2f}–{m['interval95'][1]:.2f}%."
            )
        ids = [
            request["case_id"],
            m["ad_id"],
            m["scope_id"],
            m["delivery_id"],
            m["outcome_id"],
            m["secondary_id"],
        ]
        for component in c.get("components", [])[1:]:
            ids.extend(
                [component["delivery_id"], component["outcome_id"], component["secondary_id"]]
            )
        if c.get("clearance"):
            explanation += " Preserve clearance for " + c["clearance"]["condition"] + "."
        if c["limit"]:
            ids.append(c["limit"]["limit_id"])
        if terms["shared"] and m["ad_id"] in terms["shared"]["ads"]:
            shared = terms["shared"]
            explanation += f" Shared ceiling {shared['cents'] / 100:.2f} USD effective {shared['effective_on']}."
        if "routing_audit" in m:
            ids.append(m["routing_audit"]["report_id"])
        if terms.get("selection"):
            s = terms["selection"]
            explanation += f" Whole plan projects {s['outcomes']} outcomes and {s['numerator']}/{s['denominator']} protected events."
        elif terms["block"]:
            count = c["price"] * m["outcomes"] // cents(m["spend"])
            explanation += (
                f" Exclusive quote projects {count} whole outcomes at the historical yield."
            )
        else:
            explanation += f" Ranked by observed {'net contribution' if m['objective'] == 'net_value' else 'outcomes'} per dollar, within remaining caps."
        explanations.append(dict(detail=explanation, sources=ids))
    test = proposal(case, review, unused)
    creative = creatives(case, allocations, model, vision, test)
    creative["performance_support"] = [x for x in explanations]
    creative["required_elements"] = [
        dict(ad_id=c["metrics"]["ad_id"], **c["clearance"])
        for c in terms["candidates"]
        if c.get("clearance", {}).get("pass_check")
    ]
    if test["status"] == "not requested":
        creative["hypothesis"] = None
    elif test["status"] == "proposed" and "starter tests" in request["question"].lower():
        creative["hypothesis"] = (
            "Test this line: Run the starter tests before submitting your first review."
        )
    from agent.support import contextual_records

    references["context"] = contextual_records(store, case)
    refs = citations(case, terms, experiments, creative, references)
    reasons = sorted({reason for c in terms["candidates"] for reason in c["reasons"]})
    if not terms["budget"]:
        reasons.append("no remaining budget")
    if unused and not terms["unresolved"]:
        reasons.append("no additional supported positive-yield booking within remaining caps")
    return dict(
        base,
        status="review_required"
        if terms["unresolved"]
        else ("proposed" if allocations else "hold"),
        allocations=allocations,
        unallocated_budget_usd=unused,
        constraints=terms,
        exclusions=terms["unresolved"] + reasons,
        rationale=explanations or ["No supported rollout under current constraints."],
        experiments=experiments,
        semantic_review=review,
        flags=flags,
        proposed_test=test,
        reference_only=references,
        evidence_refs=refs,
        creative=creative,
    )
