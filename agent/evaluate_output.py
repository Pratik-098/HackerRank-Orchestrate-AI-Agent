"""Re-open the actual CSV and test it against raw histories and fresh API replay."""

import json
import math
import re
from collections import Counter
from datetime import date, timedelta
from decimal import Decimal as D

from agent.clearance import observed
from agent.constraints import cents
from agent.dry_run import independent_check, require
from agent.output_schema import validate


def pair(i):
    return i["ad_variant_id"], i["scope"]["scope_id"]


def eq(a, b, tol=1e-7):
    return a is b if a is None or b is None else abs(float(a) - float(b)) <= tol


def number(x):
    return D(str(x))


def reconcile_metric(i, r, deliveries, ids):
    a, s = pair(i)
    ds = [deliveries[k] for k in i["delivery_ids"]]
    require(
        all((d["ad_id"], d["scope_id"]) == (a, s) and d["delivery_id"] in ids for d in ds),
        "delivery join",
    )
    spend = sum(number(d["spend_usd"]) for d in ds)
    require(spend == number(i["spend_usd"]), "history spend")
    count = k = n = 0
    for d in ds:
        events = [
            v
            for v in d["reports"]
            if v["stage"] == "outcome"
            and v["event"] == r["success_event"]
            and "operational dashboard" not in (v.get("measurement_definition") or "").lower()
        ]
        sec = [v for v in d["secondary_history"] if v["metric"] == r["secondary_metric"]]
        o = max(events, key=lambda v: v["reported_on"], default={})
        guard = max(sec, key=lambda v: v["reported_on"], default={})
        for v in (o, guard):
            if v:
                require(v["reported_on"] <= r["as_of"] and v["report_id"] in ids, "report ID")

        def settled(v):
            return (v.get("settles_on") or "") <= r["as_of"]

        count = count + o["count"] if o.get("count") is not None and settled(o) else None
        n = n + guard["denominator"] if guard.get("denominator") is not None else None
        k = (
            k + guard["numerator"]
            if guard.get("numerator") is not None
            and settled(guard)
            and i["secondary"]["status"] != "partial_window"
            else None
        )
    sec = i["secondary"]
    require(
        (count, k, n) == (i["qualifying_outcomes"], sec["numerator"], sec["denominator"]), "counts"
    )
    rate = k * 100 / n if n and k is not None else None
    require(eq(sec["value"], rate), "observed rate")
    if rate is None:
        require(sec["meets_limit"] is None, "unsettled compliance")
    if "fixed_cohort_bounds" in sec:
        b = sec["fixed_cohort_bounds"]
        found = re.search(r"records (\d+) misroutes among the (\d+) adjudicated", r["question"])
        low, reviewed = map(int, found.groups())
        high = low + n - reviewed
        require(
            eq(b["worst_pct"], 100 * high / n)
            and eq(b["best_pct"], 100 * low / n)
            and b["additional_tolerated"] == int(number(sec["limit"]) * n / 100) - low
            and b["passes"] == (100 * high <= sec["limit"] * n),
            "bounds",
        )
    primary = i["primary"]
    require(primary["name"] == r["objective"], "objective")
    value = None
    if r["objective"] == "net_value":
        unit = r["outcome_value_usd"]
        if not unit:
            reason = ds[0]["limits"][-1]["reason"] if ds[0]["limits"] else ""
            price = re.search(r"contribution is \$([0-9.]+)", reason, re.I)
            if not price:
                price = re.search(
                    r"\$([0-9.]+)(?: per qualifying \w+)? for " + a + r"\b", r["question"], re.I
                )
            unit = price[1] if price else None
        require(eq(i["contribution_usd"], unit), "contribution")
        margin = number(unit) - number(r["incentive_cost_usd"] or 0) if unit else None
        if count is not None and margin is not None:
            value = count * margin - spend
    elif r["objective"] == "cost_per_outcome":
        value = spend / count if count else None
    else:
        value = count
    require(eq(primary["value"], value), "primary calculation")
    if "forecast" in i:
        f = i["forecast"]
        require(f["status"] == "projected", "forecast status")
        if "combined_pct" in f:
            require(
                eq(f["market_pct"], 100 * f["numerator"] / f["denominator"]), "market projection"
            )
            return
        volume = number(f["spend_usd"]) * count / spend
        if "whole outcomes" in f["basis"]:
            volume = int(volume)
        require(eq(f["outcomes"], volume), "volume")
        if "net_value_usd" in f:
            require(
                eq(f["net_value_usd"], volume * margin - number(f["spend_usd"])), "net forecast"
            )


def verify(row, r, ctx, case, p):
    validate(row, r, **ctx)
    if p is None:
        return Counter(abstained=1)
    cells = {k: json.loads(v) for k, v in row.items() if k.endswith("_json")}
    ids = {i["source_id"] for i in cells["evidence_refs_json"]}
    allocations = cells["allocations_json"]
    independent_check(
        case, dict(p, allocations=allocations, unallocated_budget_usd=row["unallocated_budget_usd"])
    )
    stats = Counter(
        eligible=1,
        spend=int(bool(allocations)),
        hold=int(not allocations),
        placements=len(allocations),
        citations=len(ids),
        allocated_cents=sum(cents(i["allocation_usd"]) for i in allocations),
        unused_cents=cents(row["unallocated_budget_usd"]),
    )
    ds = {d["delivery_id"]: d for d in case["deliveries"]}
    funded = {pair(i): i["allocation_usd"] for i in allocations}
    metrics = cells["decision_metrics_json"]
    for i in metrics:
        reconcile_metric(i, r, ds, ids)
        stats["metrics"] += 1
        if "forecast" in i:
            stats["forecasts"] += 1
        if "fixed_cohort_bounds" in i["secondary"]:
            stats["bounds"] += 1
        if pair(i) in funded:
            require(
                not i["exclusions"] and i["forecast"]["spend_usd"] == funded[pair(i)],
                "funded evidence",
            )
            sec = i["secondary"]
            require(
                sec["meets_limit"] or sec.get("fixed_cohort_bounds", {}).get("passes"), "protection"
            )
            stats["bounded" if sec["meets_limit"] is None else "settled"] += 1
    fixed = [i["forecast"] for i in metrics if "combined_pct" in i.get("forecast", {})]
    if fixed:
        q = r["question"].lower()
        for m in metrics:
            if "forecast" not in m:
                continue
            f = m["forecast"]
            region = next(
                s["region"].lower() for s in case["scopes"] if s["scope_id"] == pair(m)[1]
            )
            ad = pair(m)[0]
            standalone = f"${f['spend_usd']:g} on {ad} in {region} for {f['outcomes']} qualifying orders from {f['denominator']} installs with {f['numerator']} expected"
            bundle = f"${f['spend_usd']:g} on {region} {ad} for {f['outcomes']}"
            require(
                standalone in q
                or (
                    bundle in q
                    and re.search(
                        rf"{f['numerator']}(?: uninstall)? from {f['denominator']} {region} installs",
                        q,
                    )
                ),
                "signed forecast",
            )
        total = sum(i["denominator"] for i in fixed)
        bad = sum(i["numerator"] for i in fixed)
        for f in fixed:
            require(
                f["combined_outcomes"] == sum(i["outcomes"] for i in fixed)
                and eq(f["combined_pct"], bad * 100 / total)
                and f["combined_pct"] <= float(r["secondary_limit_pct"]),
                "plan rate",
            )
            local = re.search(r"(\d+)% uninstall cap in every funded market", r["question"])
            require(not local or f["market_pct"] <= int(local[1]), "market limit")
    for item in cells["creative_recommendations_json"]:
        a = item["ad_variant_id"]
        require(item["source_id"] in ids, "creative source")
        if a:
            ad = next(v for v in case["ads"] if v["ad_id"] == a)
            require(any(d["ad_id"] == a for d in ds.values()), "creative link")
            if ad["ad_copy"]:
                require(ad["ad_copy"][:240] in item["reference"], "creative copy")
            for d in ds.values():
                if d["ad_id"] != a or (
                    any(k[0] == a for k in funded) and (a, d["scope_id"]) not in funded
                ):
                    continue
                for note in observed(ad, d):
                    require(
                        note["observation"] in item["reference"]
                        and note["path"] in item["reference"],
                        "frame",
                    )
                    stats["observations"] += 1
        else:
            require(
                any(
                    x.get("ad", {}).get("ad_id") == item["source_id"]
                    and x["ad"]["ad_copy"] == item["reference"]
                    for x in p["reference_only"]["context"]
                ),
                "peer copy",
            )
        stats["creative"] += 1
    for trial in cells["comparisons_json"]:
        if trial["status"] == "analyzed":
            cid = trial["comparison_id"]
            require(
                cid in ids
                and all(
                    d["delivery_id"] in trial["finding"] and d["ad_id"] in trial["finding"]
                    for d in ds.values()
                    if any(z["comparison_id"] == cid for z in d["ab_tests"])
                ),
                "comparison coverage",
            )
            stats["analyzed"] += 1
        else:
            stats[trial["feasibility"]] += 1
            if trial["feasibility"] == "blocked":
                require(trial["authorization"] == "do not book", "blocked trial")
            if "estimated_cost_usd" in trial and "options" not in trial:
                note = next(
                    (v["reason"] for v in case["limits"] if v["limit_id"] == trial.get("quote_id")),
                    "",
                )
                source = r["question"] + " " + note
                price = re.search(r"\$(\d+)(?: of media)?[ -](?:per|for each)[ -]arm", source, re.I)
                fee = re.search(r"\$(\d+) setup fee|setup is \$(\d+)", source, re.I)
                total = 2 * int(price[1]) + (int(fee[1] or fee[2]) if fee else 0)
                require(total == trial["estimated_cost_usd"], "quoted price")
                if "result_date" in trial:
                    day = re.search(r"(?:slot is|begins) (\d{4}-\d\d-\d\d|[A-Z][a-z]+ \d+)", note)[
                        1
                    ]
                    if not day[0].isdigit():
                        from datetime import datetime

                        day = (
                            datetime.strptime(day + " " + r["as_of"][:4], "%B %d %Y")
                            .date()
                            .isoformat()
                        )
                    n = int(re.search(r"(?:book|takes) (\d+) (?:distinct|unique)", note)[1])
                    daily = int(re.search(r"(\d+) (?:assigned )?per arm (?:each|per) day", note)[1])
                    cap = int(re.search(r"(\d+) available per arm", note)[1])
                    require(
                        trial["sample_per_arm"] == n
                        and trial["fits_roster"] == (n <= cap)
                        and "two days after delivery" in note.lower()
                        and date.fromisoformat(day) + timedelta(days=math.ceil(n / daily) + 2)
                        == date.fromisoformat(trial["result_date"]),
                        "quote timing",
                    )
            if "result_date" in trial:
                require(
                    trial["fits_deadline"] == (trial["result_date"] <= trial["deadline"]),
                    "deadline",
                )
            for option in trial.get("options", []):
                require(
                    option["fits_roster"]
                    == (option["sample_per_arm"] <= option["available_per_arm"])
                    and option["fits_budget"]
                    == (option["estimated_cost_usd"] <= float(row["unallocated_budget_usd"]))
                    and option["fits_deadline"] == (option["result_date"] <= option["deadline"]),
                    "slot",
                )
    if p["proposed_test"]["status"] == "deferred":
        stats["deferred"] += 1
    require(
        all(
            f"${v:.2f}" in row["rationale"] and a in row["rationale"] and s in row["rationale"]
            for (a, s), v in funded.items()
        ),
        "rationale allocations",
    )
    require(f"${float(row['unallocated_budget_usd']):.2f}" in row["rationale"], "rationale balance")
    return stats


def worked(predictions, references):
    stat = Counter()
    for key, row in predictions.items():
        ref = references[key]
        stat["eligible"] += 1

        def field(k):
            return json.loads(row[k + "_json"]), json.loads(ref[k + "_json"])

        a, b = field("allocations")
        stat["ads"] += sorted(x["ad_variant_id"] for x in a) == sorted(
            x["ad_variant_id"] for x in b
        )
        stat["placements"] += sorted(map(pair, a)) == sorted(map(pair, b))
        stat["amounts"] += sorted((pair(i), i["allocation_usd"]) for i in a) == sorted(
            (pair(i), i["allocation_usd"]) for i in b
        )
        stat["balances"] += cents(row["unallocated_budget_usd"]) == cents(
            ref["unallocated_budget_usd"]
        )
        got, wanted = field("decision_metrics")
        for i in wanted:
            m = next((j for j in got if pair(j) == pair(i)), None)
            stat["references_metrics"] += 1
            if not m:
                continue
            for name in ("primary", "secondary"):
                x, y = m[name], i[name]
                stat[name] += all(
                    x.get(k) == y.get(k)
                    for k in ("name", "unit", "status", "limit", "operator", "meets_limit")
                ) and eq(x["value"], y["value"], 0.0050001)
        x, y = field("evidence_refs")
        ids = {i["source_id"] for i in y}
        stat["wanted_refs"] += len(ids)
        stat["matched_refs"] += len(ids & {i["source_id"] for i in x})
        x, y = field("comparisons")
        stat["comparison_types"] += Counter(i["status"] for i in x) == Counter(
            i["status"] for i in y
        )
        for i in y:
            if i["status"] == "analyzed":
                stat["recorded"] += 1
                stat["matched_arms"] += any(
                    j["comparison_id"] == i["comparison_id"] and set(j["arms"]) == set(i["arms"])
                    for j in x
                )
            if "fits_budget" in i:
                stat["priced"] += 1
                stat["matched_prices"] += any(
                    all(
                        j.get(k) == i[k]
                        for k in ("estimated_cost_usd", "available_for_test_usd", "fits_budget")
                    )
                    for j in x
                )
        stat["reference_forecasts"] += sum("forecast" in i for i in wanted)
    return stat
