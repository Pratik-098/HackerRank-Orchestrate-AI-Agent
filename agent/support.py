"""Citations for both selected and rejected evidence. No sample references."""

import re


def test_requested(text):
    q = text.lower()
    return bool(
        re.search(
            r"\b(?:experiment|testable|follow.up|a/b|two.arm|creative test|opening.shot test|controlled test|future test|"
            r"later test|draft creative|next test|isolat\w*|test the|test this|test later|per arm|per-arm|test slot|"
            r"test in|test that|test with|recommend a comparison|comparison if|if we test|what to test|"
            r"current comparison|repeat it|a .*?message test|useful comparison|reserve an experiment|test should)\b",
            q,
        )
    )


def contextual_records(store, case):
    """Keep excluded audiences and named peer examples outside the candidate set."""
    r = case["request"]
    q = r["question"].casefold()
    records = []
    if any(not s["eligible"] for s in case["scopes"]) and callable(
        getattr(type(store), "references", None)
    ):
        pool = store.case(r, include_ineligible=True)
        excluded = {s["scope_id"]: s for s in pool["scopes"] if not s["eligible"]}
        for d in pool["deliveries"]:
            if d["scope_id"] in excluded:
                records.append(dict(source="excluded", delivery=d, scope=excluded[d["scope_id"]]))
    if callable(getattr(type(store), "ads", None)):
        named = {
            a["ad_id"]: a
            for a in store.ads(r["campaign_id"], source="peer")
            if a["brand"] and a["brand"].casefold() in q
        }
        if named:
            pool = store.case(r, peer=True)
            regions = {s["region"] for s in case["scopes"] if s["eligible"]}
            scopes = {s["scope_id"]: s for s in pool["scopes"] if s["region"] in regions}
            latest = {}
            for d in pool["deliveries"]:
                if d["ad_id"] in named and d["scope_id"] in scopes:
                    key = (
                        d["ad_id"],
                        scopes[d["scope_id"]]["region"],
                        scopes[d["scope_id"]]["channel"],
                    )
                    if key not in latest or d["delivery_date"] > latest[key]["delivery_date"]:
                        latest[key] = d
            for d in latest.values():
                records.append(
                    dict(
                        source="peer", ad=named[d["ad_id"]], delivery=d, scope=scopes[d["scope_id"]]
                    )
                )
    return records


def citations(case, terms, experiments, creative, references=None):
    r = case["request"]
    refs = {
        r[
            "case_id"
        ]: f"Available USD {r['budget_usd']}, {r['objective']} for {r['success_event']}, "
        f"{r['secondary_metric']} {r['secondary_operator']} {r['secondary_limit_pct']}% at {r['as_of']}."
    }
    for s in case["scopes"]:
        refs[s["scope_id"]] = (
            f"{s.get('region')} {s.get('channel')}, eligible {bool(s['eligible'])}, cap USD {s.get('max_spend_usd')}."
        )
    for c in terms["candidates"]:
        for m in c.get("components", [c["metrics"]]):
            refs[m["delivery_id"]] = (
                f"{m['date']} {m['ad_id']} in {m['scope_id']}, spend USD {m['spend']}."
            )
            if m["outcome_id"]:
                refs[m["outcome_id"]] = (
                    f"{m['event']} count {m['outcomes']} for {m['delivery_id']}."
                )
            if m["secondary_id"]:
                refs[m["secondary_id"]] = (
                    f"{m['secondary']} {m['numerator']}/{m['denominator']} over {m['window']} days, {m['secondary_status']}."
                )
            if m.get("routing_audit"):
                audit = m["routing_audit"]
                refs[audit["report_id"]] = (
                    f"Separate routing audit {audit['numerator']}/{audit['denominator']}."
                )
        if c["limit"]:
            refs[c["limit"]["limit_id"]] = c["limit"]["reason"]
        if c.get("clearance"):
            refs[c["metrics"]["ad_id"]] = (
                c["clearance"]["condition"] + " — " + str(c["clearance"]["pass_check"])
            )
    for trial in experiments:
        refs[trial["comparison_id"]] = trial["finding"] + " " + ", ".join(trial["issues"])
    for ad in creative["observations"]:
        refs.setdefault(
            ad["ad_id"], f"Supplied copy {(ad['copy'] or '')[:120]} and CTA {ad['cta']}."
        )
    for seg in creative["engagement"]:
        refs[seg["segment_report_id"]] = (
            f"{seg['ad_id']} {seg['segment_start_ms']}–{seg['segment_end_ms']} ms, {seg['cta_clicks']} CTA clicks on {seg['playbacks_at_start']} starts."
        )
    candidates = {c["metrics"]["ad_id"] for c in terms["candidates"]}
    for a in case["ads"]:
        if a["ad_id"] in candidates:
            refs.setdefault(
                a["ad_id"],
                f"Catalog variant, copy {(a.get('ad_copy') or '')[:160]}, CTA {a.get('cta')}.",
            )
    for trial in experiments:
        for arm, group in trial["arms"].items():
            refs[arm] = "Assigned deliveries " + ", ".join(
                i["metrics"]["delivery_id"] for i in group
            )
    for key in ("records", "context"):
        for item in (references or {}).get(key, []):
            d, s = item["delivery"], item["scope"]
            refs.setdefault(
                d["delivery_id"],
                f"{item['source']} reference only, {d['ad_id']} in {s['region']} on {d['delivery_date']}, spend USD {d['spend_usd']}, {d['impressions']} impressions and {d['clicks']} clicks.",
            )
            if item["source"] == "excluded" and d["outcome_reports"]:
                report = d["outcome_reports"][-1]
                refs[report["report_id"]] = (
                    f"Excluded {d['delivery_id']} in {s['scope_id']}, {report['event']} count {report['count']} as reported {report['reported_on']}."
                )
            if item.get("ad"):
                a = item["ad"]
                refs.setdefault(
                    a["ad_id"], f"{a['brand']} reference copy {(a['ad_copy'] or '')[:220]}"
                )
    return [dict(source_id=k, detail=v) for k, v in refs.items()]
