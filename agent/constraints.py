"""Conservative interpretation of historical and booking constraints."""

import re
from collections import Counter
from decimal import Decimal, InvalidOperation

from agent.metrics import analyze


def cents(value):
    try:
        amount = Decimal(str(value)) * 100
    except InvalidOperation as exc:
        raise ValueError("Invalid monetary value") from exc
    if not amount.is_finite() or amount < 0 or amount != int(amount):
        raise ValueError("Expected nonnegative whole cents")
    return int(amount)


def unit_price(r, d):
    q = r["question"]
    values = [r["outcome_value_usd"]] if r["outcome_value_usd"] else []
    revisions = []
    for day, body in re.findall(
        r"signed contribution terms published and effective on (\d{4}-\d\d-\d\d) (.+?)(?:\.(?=\s|$)|$)",
        q,
        re.I,
    ):
        if day <= r["as_of"] and "per qualifying" in body.lower():
            for value, ad in re.findall(
                r"\$(\d+(?:\.\d+)?)(?: per qualifying \w+)? for (ad_\d+)\b", body, re.I
            ):
                if ad == d["ad_id"]:
                    revisions.append((day, value))
    if revisions:
        latest = max(t for t, _ in revisions)
        values.extend(value for day, value in revisions if day == latest)
    if d["limits"]:
        reason = d["limits"][-1]["reason"]
        if "signed" in reason.lower():
            values.extend(
                re.findall(r"Contribution is \$(\d+(?:\.\d+)?) per qualifying", reason, re.I)
            )
    return values[0] if len({Decimal(str(v)) for v in values}) == 1 else None


def protected_status(m):
    if m["rate"] is None or m["secondary_status"] != "confirmed" or not m["window"]:
        return "insufficient"
    if m["meets_limit"] is False:
        return "violation"
    low, high = m["interval95"]
    supported = high <= m["limit"] if m["operator"] == "<=" else low >= m["limit"]
    return "compliant" if supported and m["meets_limit"] else "insufficient"


def interpret(case, *, conservative=True, policy=None):
    if policy:
        conservative = False
    r = case["request"]
    q = r["question"].lower()
    if case["peer"]:
        raise ValueError("Peer evidence cannot authorize bookings")
    budget = cents(r["budget_usd"])
    scopes = {s["scope_id"]: s for s in case["scopes"] if s["eligible"]}
    caps = {
        k: budget if s["max_spend_usd"] is None else cents(s["max_spend_usd"])
        for k, s in scopes.items()
    }
    minimums = set(map(int, re.findall(r"at least (\d+) confirmed outcomes", q)))
    unresolved = []
    brief = case["brief"]
    if (
        brief["objective"],
        brief["event"],
        brief["protected"],
        brief["operator"],
        brief["limit_pct"],
    ) != (
        r["objective"],
        r["success_event"],
        r["secondary_metric"],
        r["secondary_operator"],
        float(r["secondary_limit_pct"]),
    ):
        unresolved.append("conflicting brief and request fields")
    catalog = {
        a["ad_id"]: a
        for a in case["ads"]
        if a["ad_source"] == "campaign" and a["campaign_id"] == r["campaign_id"]
    }
    if any(
        x in q for x in ("do not book", "no rollout authorized", "do not spend", "no rollout spend")
    ):
        unresolved.append("explicit hold")
    for marker in (
        "bundle overlaps",
        "worst-case rate",
        "worst case rate",
        "assignment audit",
        "artwork clearance",
        "placement approval requires",
    ):
        if marker in q and not policy:
            unresolved.append("manual reconciliation required for " + marker)
    shared = None
    if "shared cap" in q:
        members = re.findall(r"shared cap covers (ad_\d+) and (ad_\d+) together", q)
        quotes = [
            (day, cents(value))
            for day, value in re.findall(
                r"shared cap (?:published and )?effective on (\d{4}-\d\d-\d\d) (?:was|is) \$(\d+(?:\.\d+)?)",
                q,
            )
            if day <= r["as_of"]
        ]
        if len(members) != 1 or not quotes or not set(members[0]) <= catalog.keys():
            unresolved.append("unverified shared cap")
        else:
            day, amount = max(quotes)
            if any(v != amount for dt, v in quotes if dt == day):
                unresolved.append("conflicting shared cap")
            shared = dict(ads=members[0], effective_on=day, cents=amount)
    if len(minimums) > 1:
        unresolved.append("conflicting minimums")
    block = any(
        x in q for x in ("no partial", "full-budget alternatives", "one more $", "indivisible")
    )
    quote = re.search(r"one more \$([\d.]+) block", q)
    if "one more $" in q and (not quote or cents(quote[1]) != budget):
        unresolved.append("fixed quote differs from remaining budget")
    if re.search(r"at most one(?! misroute)|only one reservation|one complete", q) and not block:
        unresolved.append("unresolved exclusivity")
    pairs = Counter((d["ad_id"], d["scope_id"]) for d in case["deliveries"])
    candidates = []
    for d in case["deliveries"]:
        unit = unit_price(r, d)
        m = analyze(case, d, unit_value=unit)
        m["protected_status"] = protected_status(m)
        reasons = []
        ad = catalog.get(d["ad_id"])
        if not ad or any(not item.get("recognized") for item in ad["media"]):
            reasons.append("missing or invalid campaign creative")
        if conservative and m["protected_status"] != "compliant":
            reasons.append("protected " + m["protected_status"])
        if m["outcomes"] is not None and m["outcomes"] < 0:
            reasons.append("negative outcome count")
        if m["definition"] and re.search(
            r"partial window|incomplete attribution|provisional", m["definition"], re.I
        ):
            reasons.append("incomplete attribution")
        if "zero live-mode misroutes" in q:
            audits = [
                x for x in d["secondary_history"] if x["metric"] == "live_mode_misrouting_rate"
            ]
            if not audits or audits[-1]["numerator"] != 0 or not audits[-1]["denominator"]:
                reasons.append("separate zero-misroute audit not passed")
            else:
                m["routing_audit"] = audits[-1]
        cap = caps.get(d["scope_id"], 0)
        limit = d["limits"][-1] if d["limits"] else {}
        price = budget if "one more $" in q else None
        if limit:
            if any(
                x in limit["reason"].lower()
                for x in (
                    "artwork must",
                    "must show",
                    "clearance. keep",
                    "trafficking handoff",
                    "silent graphic cut",
                    "talent window",
                    "caption-only placement",
                    "must display",
                    "must feature",
                    "must explicitly",
                    "placement sign-off",
                )
            ):
                reasons.append("asset clearance needs independent verification")
            cap = min(cap, cents(limit["max_spend_usd"]))
            if (
                "signed indivisible" in limit["reason"].lower()
                or "signed account finance" in limit["reason"].lower()
            ):
                price = cents(limit["max_spend_usd"])
                signed = re.search(r"\$([0-9]+(?:\.\d+)?) (?:total|booking)", limit["reason"], re.I)
                if not signed or cents(signed[1]) != price or not block:
                    reasons.append("conflicting or unverified signed price")
            if len(d["limits"]) > 1:
                prev = d["limits"][-2]
                if (prev["effective_on"], prev["reported_on"]) == (
                    limit["effective_on"],
                    limit["reported_on"],
                ):
                    reasons.append("ambiguous cap revision")
            if "provisional" in limit["reason"].lower():
                reasons.append("provisional terms")
        if not m["eligible"] or cap == 0:
            reasons.append("closed placement")
        if pairs[m["ad_id"], m["scope_id"]] > 1:
            reasons.append("multiple delivery cohorts require reconciliation")
        if m["meets_limit"] is not True:
            reasons.append(
                "protected check " + ("failed" if m["meets_limit"] is False else "unsettled")
            )
        if m["primary"] is None or not m["outcomes"] or not m["spend"]:
            reasons.append("missing objective evidence or positive yield")
        if m["objective"] == "net_value" and unit is None:
            reasons.append("unresolved contribution")
        if m["outcomes"] is not None and m["outcomes"] < max(minimums, default=0):
            reasons.append("below required confirmed count")
        capacity = limit.get("remaining_capacity")
        if capacity is not None and m["outcomes"]:
            cap = min(cap, cents(m["spend"]) * capacity // m["outcomes"])
        if block and (price is None or price > cap):
            reasons.append("block price unverified or exceeds cap")
        candidates.append(
            dict(
                metrics=m,
                reasons=reasons,
                cap=cap,
                price=price,
                unit=unit,
                limit=limit,
                scope=scopes.get(m["scope_id"]),
            )
        )

    def cohort_key(candidate):
        m = candidate["metrics"]
        # A reconciliation note revises counts under the request's event.
        # Keep explicit window terms and any other measurement definition.
        text = m["definition"] or ""
        if policy and text == "Final unique qualifying outcomes after reconciliation.":
            text = ""
        if policy and ". Signed review replacing the cumulative snapshot." in text:
            prefix, revision = text.split(". Signed review replacing the cumulative snapshot.", 1)
            if not re.search(r"window|within|days?|hours?", revision, re.I):
                text = prefix + "."
        if text.startswith("Signed review replacing the cumulative snapshot.") and not re.search(
            r"window|within|days?|hours?", text, re.I
        ):
            text = ""
        return m["event"], m["window"], text

    for sid in scopes:
        group = [c for c in candidates if not c["reasons"] and c["metrics"]["scope_id"] == sid]
        if len({cohort_key(c) for c in group}) > 1:
            for c in group:
                c["reasons"].append("different measurement windows or definitions require review")
    terms = dict(
        case_id=r["case_id"],
        budget=budget,
        scopes=scopes,
        caps=caps,
        conservative=conservative,
        objective=r["objective"],
        event=r["success_event"],
        cutoff=r["as_of"],
        attribution=case["brief"]["fields"]["Qualifying outcome"],
        terms=r["question"],
        protected=(r["secondary_metric"], r["secondary_operator"], float(r["secondary_limit_pct"])),
        minimum=max(minimums, default=0),
        block=block,
        unresolved=unresolved,
        candidates=candidates,
        shared=shared,
        incentive=r["incentive_cost_usd"] or 0,
    )
    if policy:
        from agent.calibration import calibrate

        return calibrate(case, terms, policy)
    return terms
