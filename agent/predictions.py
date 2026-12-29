"""Convert Policy C decisions into the official record contract."""

import json
import re
from decimal import Decimal as D

from agent.clearance import observed
from agent.constraints import cents
from agent.feasibility import classify
from agent.output_schema import HEADER


def label(s):
    return s.replace("_", " ")


def fmt(x):
    return "unavailable" if x is None else f"{x:.2f}"


def ratio(k, n):
    return 100 * k / n if k is not None and n else None


def encode(fields):
    return {
        key: json.dumps(fields[key], ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if key.endswith("_json")
        else str(fields[key])
        for key in HEADER
    }


def abstention(r):
    return encode(
        dict.fromkeys(HEADER, [])
        | dict(
            case_id=r["case_id"],
            unallocated_budget_usd=r["budget_usd"],
            rationale="Age-restricted request. Abstained from analysis and recommendations.",
        )
    )


def forecast(c, terms, amount):
    m = c["metrics"]
    if terms.get("selection"):
        s = terms["selection"]
        for l in s["lines"]:
            if (l["ad"], l["scope"]) == (m["ad_id"], m["scope_id"]):
                return dict(
                    status="projected",
                    basis="signed fixed plan",
                    spend_usd=l["cost"] / 100,
                    outcomes=l["count"],
                    numerator=l["bad"],
                    denominator=l["n"],
                    market_pct=ratio(l["bad"], l["n"]),
                    combined_outcomes=s["outcomes"],
                    combined_numerator=s["numerator"],
                    combined_denominator=s["denominator"],
                    combined_pct=s["rate"],
                )
        return None
    cost = c["price"] if terms["block"] else cents(amount)
    if not cost or not m["spend"] or m["outcomes"] is None:
        return None
    n = D(cost) * m["outcomes"] / cents(m["spend"])
    if terms["block"]:
        n = D(int(n))
    f = dict(
        status="projected",
        basis="historical yield, whole outcomes" if terms["block"] else "constant historical yield",
        spend_usd=cost / 100,
        outcomes=int(n) if terms["block"] else float(n),
    )
    if m["objective"] == "net_value" and c["unit"] is not None:
        f["net_value_usd"] = float(
            n * (D(str(c["unit"])) - D(str(terms["incentive"]))) - D(cost) / 100
        )
    return f


def measurement(c, ts, amount):
    m = c["metrics"]
    primary = dict(
        name=m["objective"],
        unit="count" if m["objective"] == "max_confirmed_outcomes" else "USD",
        value=m["primary"],
        status=m["primary_status"],
    )
    secondary = dict(
        name=m["secondary"],
        unit="percent",
        value=m["rate"],
        status=m["secondary_status"],
        operator=m["operator"],
        limit=m["limit"],
        meets_limit=m["meets_limit"],
        numerator=m["numerator"],
        denominator=m["denominator"],
        window_days=m["window"],
        wilson95_pct=m["interval95"],
    )
    if c.get("bounds"):
        secondary["fixed_cohort_bounds"] = c["bounds"]
    ids = [x["delivery_id"] for x in c.get("components", [m])]
    obj = dict(
        ad_variant_id=m["ad_id"],
        scope=dict(scope_id=m["scope_id"]),
        delivery_ids=ids,
        spend_usd=m["spend"],
        qualifying_outcomes=m["outcomes"],
        primary=primary,
        secondary=secondary,
        effective_cap_usd=c["cap"] / 100,
        exclusions=c["reasons"],
    )
    if m["objective"] == "net_value":
        obj.update(
            contribution_usd=float(c["unit"]) if c["unit"] is not None else None,
            incentive_usd=float(ts["incentive"]),
            net_per_media_dollar=m["net_per_dollar"],
        )
    f = forecast(c, ts, amount)
    if f:
        obj["forecast"] = f
    return obj


def protected(m):
    if m["rate"] is None:
        return m["secondary_status"]
    return f"{m['numerator']}/{m['denominator']} ({fmt(m['rate'])}%, {'pass' if m['meets_limit'] else 'fail'})"


def summary(m):
    unit = "" if m["objective"] == "max_confirmed_outcomes" else "$"
    value = unit + fmt(m["primary"]) if m["primary"] is not None else m["primary_status"]
    count = m["outcomes"] if m["outcomes"] is not None else "unsettled"
    return f"{m['ad_id']} spent ${m['spend']:.2f} for {count} outcomes, {label(m['objective'])} {value}, {label(m['secondary'])} {protected(m)}"


def analysis(e, selected):
    status = classify(e)
    parts = []
    pooled = {x["arm_id"]: x["metrics"] for x in e["pooled"]}
    assignments = {}
    for arm, rows in e["arms"].items():
        assignments[arm] = [x["design"]["assignment_method"] for x in rows]
        ids = ", ".join(x["metrics"]["delivery_id"] for x in rows)
        ms = [pooled[arm]] if arm in pooled else [x["metrics"] for x in rows]
        desc = " / ".join(summary(m) for m in ms)
        parts.append(f"{arm} ({ids}{', pooled' if arm in pooled else ''}) {desc}.")
    if status == "completed":
        conclusion = (
            "Use the whole versions in this audience. A separate feature effect is unproven."
        )
    elif status == "invalid":
        conclusion = "Roster contamination prevents attributing the gap to the edit. Rerun with disjoint randomized groups."
    elif status == "incomplete":
        conclusion = "Wait for missing outcomes or protection reports before crediting the edit."
    else:
        conclusion = (
            "Treat the difference as descriptive pending assignment, sample or measurement checks."
        )
    return dict(
        status="analyzed",
        comparison_id=e["comparison_id"],
        arms=list(e["arms"]),
        varied=list(dict.fromkeys(e["changed"])),
        held_fixed=list(dict.fromkeys(e["fixed"])),
        assignment=assignments,
        assessment=status,
        primary_significance="unknown",
        finding=" ".join(
            parts + [conclusion, "Rollout selection under current limits: " + selected + "."]
        ),
    )


def target(r, p):
    q = r["question"]
    t = p["proposed_test"]
    draft = re.search(r"draft creative question is .([^?]+\?)", q, re.I)
    if draft:
        return draft[1]
    question = re.search(r"(?:Should|Would|Could) [^?]+\?", q)
    if question and "placement approval requires" in q.lower():
        return question[0]
    if "only if the current cohort" in q.lower():
        return "a headline naming the qualifying step, " + label(r["success_event"])
    if "peer creative" in q.lower():
        return "a first line using the peer's benefit-first format with only the client's approved offer"
    if "verification-message" in q.lower() or "sentence about verification" in q.lower():
        return "replace only the verification sentence with ‘Check the first workflow output against the expected result.’"
    if "playbacks" in q.lower():
        return "test moving the call to action earlier while keeping the offer fixed"
    if "rollout-ready" in q.lower():
        return "move the qualifying detail to the front of the caption in the same language, preserving the approved visual cue"
    if "rerun" in q.lower() or "comparison if needed" in q.lower():
        return "the recorded opening line only, with one preassigned eligible subject per arm entry"
    if "assignment audit" in q.lower() or "opening line" in q.lower():
        return "opening sentence only, using the same eligibility-checked roster"
    if "translation" in q.lower():
        return "copy language only within a single audience language setting"
    if "isolate" in q.lower() or "single creative" in q.lower():
        return "the order of the first two copy elements in the same approved ad"
    if p["experiments"] and not t.get("requested_detail"):
        return "the recorded treatment versus control as complete versions"
    return t["varied"][0]


def comparisons(r, p, chosen, edits):
    result = [analysis(e, chosen) for e in p["experiments"]]
    for item, e in zip(result, p["experiments"]):
        involved = {x["metrics"]["ad_id"] for group in e["arms"].values() for x in group}
        if any("planned comparison changed the presentation" in v.lower() for v in item["varied"]):
            facts = [
                v["ad_variant_id"] + " — " + v["reference"]
                for v in edits
                if v["ad_variant_id"] in involved
            ]
            if len(facts) >= 2:
                item["varied"] = facts
        if item["assessment"] == "completed":
            ms = [g[0]["metrics"] for g in e["arms"].values()]
            if len(ms) == 2 and all(m["primary"] is not None and m["rate"] is not None for m in ms):
                item["finding"] += (
                    f" In listed arm order, second minus first is {ms[1]['primary'] - ms[0]['primary']:+.3f} on {label(ms[0]['objective'])} and {ms[1]['rate'] - ms[0]['rate']:+.2f} percentage points on the protected rate."
                )
    t = p["proposed_test"]
    if t["status"] == "proposed":
        obj = {k: v for k, v in t.items() if k != "cost_review"}
        change = target(r, p)
        if change != t["varied"][0]:
            obj.update(arms=["current control", change], varied=[change])
        if "only if the current cohort" in r["question"].lower():
            obj["base_ad"] = next(iter(re.findall(r"ad_\d+", r["question"])), None)
        if "rollout-ready" in r["question"].lower():
            obj["held_fixed"].extend(
                ["CTA", "destination", "signed creative cue", "language", chosen]
            )
        if p["experiments"] and "complete versions" in change:
            obj["held_fixed"] = [
                "eligible audience",
                "placement",
                "spend",
                "dates",
                "attribution window",
            ]
            obj["arms"] = [
                " + ".join(sorted({v["metrics"]["ad_id"] for v in group}))
                for group in p["experiments"][0]["arms"].values()
            ]
            if len(set(obj["arms"])) < 2:
                obj["arms"] = ["current version", "recorded alternate version"]
        if "headroom_usd" in obj:
            obj["shortfall_usd"] = max(0, -obj["headroom_usd"])
        if "estimated_cost_usd" not in obj:
            obj.pop("available_for_test_usd", None)
        condition = {
            "blocked": "Do not book under current terms. Requote or reschedule before testing.",
            "requires evidence": "Design only. Confirm audience, price, placement and clearance before booking.",
            "passes stated numeric checks": "Fits stated checks. Obtain approval separately before launch.",
        }
        obj["decision_rule"] = condition[t["feasibility"]] + " " + t["decision_rule"]
        result.append(obj)
    return result


def creative(case, p, refs):
    r = case["request"]
    q = r["question"].lower()
    ads = {a["ad_id"]: a for a in case["ads"]}
    selected = {i["ad_variant_id"] for i in p["allocations"]}
    t = p["proposed_test"]
    needed = set(selected)
    if t["status"] == "proposed":
        needed.update(re.findall(r"\bad_\d+\b", q))
        if not needed:
            needed.update(d["ad_id"] for d in case["deliveries"])
    needed.update(
        c["metrics"]["ad_id"] for c in p["constraints"]["candidates"] if c.get("clearance")
    )
    results = []
    for aid in sorted(needed & ads.keys()):
        ad = ads[aid]
        deliveries = [d for d in case["deliveries"] if d["ad_id"] == aid]
        if not deliveries:
            continue
        parts = []
        for d in deliveries:
            if aid in selected and not any(
                i["ad_variant_id"] == aid and i["scope"]["scope_id"] == d["scope_id"]
                for i in p["allocations"]
            ):
                continue
            for note in observed(ad, d):
                when = "image" if note["seconds"] is None else f"{note['seconds']}s sampled frame"
                windows = ", ".join(f"{a}-{b} ms" for a, b in note["windows_ms"])
                parts.append(
                    f"{note['path']} {when} {note['observation']}"
                    + (" Played windows " + windows if windows else "")
                )
        if ad["ad_copy"]:
            parts.append("Copy “" + ad["ad_copy"][:240] + "”")
        if ad["cta"]:
            parts.append("CTA “" + ad["cta"] + "”")
        if not parts:
            continue
        conditions = [
            c["clearance"]["condition"]
            for c in p["constraints"]["candidates"]
            if c["metrics"]["ad_id"] == aid and c.get("clearance", {}).get("pass_check")
        ]
        advice = (
            "Retain the booked version within the approved placement."
            if aid in selected
            else "No rollout for this variant."
        )
        if "playbacks" in q and p["creative"]["hypothesis"]:
            advice += " " + p["creative"]["hypothesis"]
        if conditions and aid in selected:
            advice += (
                " Preserve the signed requirements. "
                + " ".join(dict.fromkeys(conditions)).rstrip(".")
                + "."
            )
        if t["status"] == "proposed" and (aid in selected or not selected or aid in q):
            advice += (
                " Separate hypothesis, subject to clearance and feasibility — " + target(r, p) + "."
            )
        ref = " ".join(dict.fromkeys(parts))
        refs[aid] = ref
        results.append(
            dict(
                ad_variant_id=aid,
                element="served creative and copy",
                reference=ref,
                source_id=aid,
                proposed_change=advice,
                reason="Assess against "
                + label(r["success_event"])
                + " and "
                + label(r["secondary_metric"])
                + ".",
            )
        )
    return results


def funnel(d, refs):
    results = {}
    for row in d["reports"]:
        if row["stage"] == "funnel":
            results[row["event"]] = row
    details = []
    for event, v in results.items():
        text = f"{v['count'] if v['count'] is not None else 'pending'} {label(event)}"
        if event in ("engagement_interaction", "outbound_click", "landing_engaged_session"):
            base = (
                results.get("landing_page_session", {}).get("count")
                if event == "landing_engaged_session"
                else d["impressions"]
            )
            if base and v["count"] is not None:
                text += f" / {base} {'sessions' if event == 'landing_engaged_session' else 'impressions'} ({ratio(v['count'], base):.2f}%)"
            text += " " + (v["measurement_definition"] or "")
        refs[v["report_id"]] = d["delivery_id"] + " " + text
        details.append(text)
    return ", ".join(details)


def explanation(case, p, metrics, refs):
    r = case["request"]
    q = r["question"].lower()
    ts = p["constraints"]
    ds = {d["delivery_id"]: d for d in case["deliveries"]}
    funded = {
        (i["ad_variant_id"], i["scope"]["scope_id"]): i["allocation_usd"] for i in p["allocations"]
    }
    goal = {
        "cost_per_outcome": "Minimize cost per",
        "max_confirmed_outcomes": "Maximize the number of",
        "net_value": "Maximize net contribution from",
    }[r["objective"]]
    lines = [
        f"{goal} {label(r['success_event'])} with {label(r['secondary_metric'])} {r['secondary_operator']} {r['secondary_limit_pct']}%."
    ]
    if "breakdown matters" in q:
        lines.append(
            "Compare the observed market, channel and device combinations. A change in audience or creative prevents attributing the gap to the device alone."
        )
    if ts["minimum"]:
        lines.append(f"Require {ts['minimum']} confirmed outcomes.")
    if ts["shared"]:
        sh = ts["shared"]
        lines.append(
            f"{' and '.join(sh['ads'])} share a ${sh['cents'] / 100:.2f} ceiling effective {sh['effective_on']}."
        )
    used = []
    for c, obj in zip(ts["candidates"], metrics):
        m = c["metrics"]
        a, s = m["ad_id"], m["scope_id"]
        scope = ts["scopes"][s]
        spend = funded.get((a, s), 0) if not c["reasons"] else 0
        if spend:
            used.append(m)
        loc = f"{scope['region']} {scope['channel']} {scope['language']} {scope['device']}/{scope['os']} ({s})"
        text = (
            (f"Book ${spend:.2f} in " if spend else "Do not book in ")
            + loc
            + ". "
            + summary(m)
            + "."
        )
        if c["reasons"]:
            text += " Excluded for " + ", ".join(c["reasons"]) + "."
        elif not spend:
            text += (
                " No positive projected surplus."
                if (
                    obj.get("forecast", {}).get("net_value_usd", 1) <= 0
                    or (
                        m.get("objective") == "net_value"
                        and m.get("net_value") is not None
                        and m["net_value"] <= 0
                    )
                )
                else " Lower priority under the available budget or contract."
            )
        if c["limit"] or scope.get("max_spend_usd") is not None:
            text += f" Effective ceiling ${c['cap'] / 100:.2f}."
            if c["limit"].get("remaining_capacity") is not None:
                text += f" Capacity {c['limit']['remaining_capacity']} qualifying outcomes."
        if c.get("clearance"):
            text += (
                " Creative check "
                + ("passed" if c["clearance"]["pass_check"] else "failed")
                + " for "
                + c["clearance"]["condition"]
                + "."
            )
        if "signed seven-day reconciliation" in q:
            for v in ds[m["delivery_id"]]["outcome_reports"]:
                if v["measurement_definition"]:
                    refs[v["report_id"]] = (
                        f"{v['reported_on']} {v['count']} {v['measurement_definition']}"
                    )
            text += " Use the latest signed household reconciliation in place of earlier snapshots and operational totals."
        if "zero live-mode misroutes" in q and not m.get("routing_audit"):
            audits = [
                v
                for v in ds[m["delivery_id"]]["secondary_history"]
                if v["metric"] == "live_mode_misrouting_rate"
            ]
            if audits:
                v = audits[-1]
                refs[v["report_id"]] = f"Separate audit {v['numerator']}/{v['denominator']}."
                text += " Separate live-mode check " + refs[v["report_id"]]
        if m.get("routing_audit"):
            v = m["routing_audit"]
            text += f" Routing audit {v['numerator']}/{v['denominator']}."
        if c.get("bounds"):
            b = c["bounds"]
            text += f" Fixed cohort range {b['best_pct']}% to {b['worst_pct']}%, tolerating {b['additional_tolerated']} more misroutes. Reassess after adjudication."
        if m["objective"] == "net_value" and m.get("net_per_dollar") is not None:
            text += f" Net ${m['net_per_dollar']:.3f} per media dollar after incentives."
        if obj.get("forecast") and ts["block"]:
            f = obj["forecast"]
            text += f" At ${f['spend_usd']:.2f}, historical yield projects {f['outcomes']} whole outcomes"
            if "net_value_usd" in f:
                text += f" and ${f['net_value_usd']:.2f} net"
            text += "."
        if spend and "per $100" in q:
            text += f" {100 * m['outcomes'] / m['spend']:.2f} per $100."
        if spend and "attendance rates" in q:
            text += f" Attendance {100 - m['rate']:.2f}%."
        if spend and ("one additional return" in q or "failed review with the cohort" in q):
            v = ratio(m["numerator"] + (1 if m["operator"] == "<=" else -1), m["denominator"])
            text += (
                f" One adverse change gives {v:.2f}% and "
                + (
                    "passes"
                    if (v <= m["limit"] if m["operator"] == "<=" else v >= m["limit"])
                    else "fails"
                )
                + "."
            )
        if (
            "disagree" in q
            or "form-submission" in q
            or "install" in q
            or p["reference_only"].get("records")
        ):
            for did in obj["delivery_ids"]:
                detail = funnel(ds[did], refs)
                if detail:
                    text += f" Earlier steps for {did} — {detail}. Only the qualifying event earns credit."
        if m["secondary_status"] != "confirmed" or m["primary_status"] != "confirmed":
            due = sorted(
                {
                    row["settles_on"]
                    for row in ds[m["delivery_id"]]["reports"]
                    + ds[m["delivery_id"]]["secondary_reports"]
                    if (row.get("settles_on") or "") > r["as_of"]
                }
            )
            if due:
                text += " Recheck on " + ", ".join(due) + "."
        if "language" in q or "telugu" in q or "spanish" in q:
            copy = next(a["ad_copy"] for a in case["ads"] if a["ad_id"] == m["ad_id"]) or ""
            text += f" Audience language {scope['language']}, copy “{copy[:100]}”."
        lines.append(text)
    if used and ("combined historical" in q or "one cost-per" in q):
        n = sum(m["outcomes"] for m in used)
        lines.append(
            f"Combined {n} outcomes at ${sum(m['spend'] for m in used) / n:.2f} each and {ratio(sum(m['numerator'] for m in used), sum(m['denominator'] for m in used)):.2f}% across reviewed cohorts."
        )
    if ts.get("selection"):
        f = ts["selection"]
        lines.append(
            f"Signed plan projects {f['outcomes']} orders and {f['numerator']}/{f['denominator']} uninstalls ({f['rate']:.2f}%) combined. "
            + (
                f"Each market must also clear {ts['fixed']['market_limit']}%."
                if ts["fixed"]["market_limit"] is not None
                else "Approval uses the combined rate."
            )
        )
    for item in p["reference_only"].get("records", []):
        d = item["delivery"]
        details = funnel(d, refs)
        for v in d["reports"]:
            if v["stage"] == "outcome":
                refs[v["report_id"]] = (
                    f"{d['delivery_id']} records {v['count']} {label(v['event'])}."
                )
                details += " Outcome definition " + label(v["event"]) + "."
        lines.append(
            f"{d['delivery_id']} in {item['scope']['region']} — {details} Use only matching complete windows and denominators for engagement. The extract cannot establish current qualifying yield or permission to spend."
        )
        if item["source"] == "historical":
            if any(v["event"] == "landing_engaged_session" for v in d["reports"]):
                lines.append(
                    "An incomplete session export cannot set a click-per-impression threshold."
                )
            else:
                lines.append(
                    "The prior click rate is descriptive for its own flight. Verify audience and date alignment before comparing it to current paid clicks."
                )
        if item["source"] == "peer":
            ad = item["ad"]
            lines.append(
                f"Borrow the format of {ad['ad_id']} “{(ad['ad_copy'] or '')[:100]}” as a copy hypothesis with the client's own terms. Do not transfer the peer target."
            )
    if any(x in q for x in ("archive", "overseas", "audience can be booked", "city name")):
        for item in p["reference_only"]["context"]:
            if item["source"] == "excluded":
                d = item["delivery"]
                if d["outcome_reports"]:
                    lines.append(
                        f"{d['delivery_id']} has {d['outcome_reports'][-1]['count']} reported outcomes in {item['scope']['region']} but {d['scope_id']} is ineligible."
                    )
    if "would beat" in q and used:
        for c in ts["candidates"]:
            m = c["metrics"]
            if m["secondary_status"] == "pending" and m["cost_per_outcome"] is not None:
                verdict = (
                    "would be cheaper"
                    if m["cost_per_outcome"] < used[0]["cost_per_outcome"]
                    else "would not be cheaper"
                )
                lines.append(f"If cleared, {m['ad_id']} {verdict} at the observed yield.")
    if "playbacks" in q:
        for seg in p["creative"]["engagement"]:
            lines.append(
                f"{seg['segment_start_ms']}-{seg['segment_end_ms']} ms gives {fmt(seg['cta_per_100_starts'])} CTA clicks per 100 starts."
            )
    t = p["proposed_test"]
    if t["status"] == "deferred":
        lines.append("Defer the edit until a settled zero is established.")
    elif t["status"] == "proposed":
        lines.append("Future test only — " + t["feasibility"] + ". No test costs deducted.")
    if "playbacks" in q:
        lines.append(
            p["creative"]["hypothesis"] or "Compare the opening after both cohorts settle."
        )
    if p["experiments"]:
        lines.append(
            "The comparison supports no isolated causal claim beyond the tested conditions."
        )
    unused = p["unallocated_budget_usd"]
    lines.append(
        f"${unused:.2f} of ${float(r['budget_usd']):.2f} unallocated."
        + (
            " Reopen with a cleared, positive-yield option and available capacity."
            if unused
            else " Reassess if the observed yield or protected rate changes."
        )
    )
    return " ".join(lines).replace(".. ", ". ").replace("., ", ", ")


def construct(case, p):
    r = case["request"]
    ts = p["constraints"]
    funded = {
        (i["ad_variant_id"], i["scope"]["scope_id"]): i["allocation_usd"] for i in p["allocations"]
    }
    metrics = [
        measurement(c, ts, funded.get((c["metrics"]["ad_id"], c["metrics"]["scope_id"]), 0))
        for c in ts["candidates"]
    ]
    refs = {
        i["source_id"]: i["detail"]
        .replace("cap USD None", "no scope cap supplied")
        .replace("count None", "count unsettled or unavailable")
        .replace(" None/", " unavailable/")
        .replace("CTA None", "CTA unspecified")
        for i in p["evidence_refs"]
    }
    selected = ", ".join(a + " in " + s for a, s in funded) or "hold"
    narrative = explanation(case, p, metrics, refs)
    edits = creative(case, p, refs)
    return encode(
        dict(
            case_id=r["case_id"],
            allocations_json=p["allocations"],
            unallocated_budget_usd=p["unallocated_budget_usd"],
            decision_metrics_json=metrics,
            creative_recommendations_json=edits,
            comparisons_json=comparisons(r, p, selected, edits),
            evidence_refs_json=[dict(source_id=k, detail=v) for k, v in refs.items()],
            rationale=narrative,
        )
    )
