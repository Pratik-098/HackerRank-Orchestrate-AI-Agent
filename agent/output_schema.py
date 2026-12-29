"""Read-only structural and accounting checks for the published plan contract."""

import csv
import json
from decimal import Decimal

HEADER = "case_id allocations_json unallocated_budget_usd decision_metrics_json creative_recommendations_json comparisons_json evidence_refs_json rationale".split()
STATUS = {"confirmed", "pending", "partial_window", "unavailable", "projected"}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(x):
    return type(x) in (int, float, Decimal) and Decimal(str(x)).is_finite()


def money(x):
    check(number(x), "USD type")
    v = Decimal(str(x))
    check(v >= 0 and v * 100 == int(v * 100), "USD precision")
    return v


def words(x):
    return isinstance(x, str) and bool(x.strip())


def unique(pairs):
    check(len(dict(pairs)) == len(pairs), "duplicate JSON key")
    return dict(pairs)


def validate(row, request, known=None, eligible_pairs=None, abstain=False, arms=None):
    check(
        list(row) == HEADER and row["case_id"] == request["case_id"] and words(row["rationale"]),
        "row identity or rationale",
    )
    cells = {}
    for k in HEADER:
        if k.endswith("_json"):
            items = json.loads(
                row[k],
                object_pairs_hook=unique,
                parse_float=Decimal,
                parse_constant=lambda v: check(False, "nonfinite"),
            )
            check(type(items) == list and all(type(i) == dict for i in items), k)
            cells[k] = items
    balance = money(Decimal(row["unallocated_budget_usd"]))
    refs = set()
    for item in cells["evidence_refs_json"]:
        check(words(item.get("source_id")) and words(item.get("detail")), "citation")
        refs.add(item["source_id"])
    check(known is None or refs <= known, "unknown citation")
    if abstain:
        check(not any(cells.values()), "restricted content")
    else:
        check(refs, "missing support")

    def pair(i):
        ad = i.get("ad_variant_id")
        scope = i.get("scope")
        check(words(ad) and isinstance(scope, dict) and words(scope.get("scope_id")), "pair")
        check(known is None or {ad, scope["scope_id"]} <= known, "unknown pair")
        return ad, scope["scope_id"]

    funded = set()
    total = balance
    for i in cells["allocations_json"]:
        key = pair(i)
        check(
            key not in funded and (eligible_pairs is None or key in eligible_pairs),
            "duplicate or ineligible",
        )
        funded.add(key)
        value = money(i.get("allocation_usd"))
        check(value > 0, "empty allocation")
        total += value
    check(total == money(Decimal(str(request["budget_usd"]))), "balance")
    metrics = set()
    for i in cells["decision_metrics_json"]:
        metrics.add(pair(i))
        for k in ("primary", "secondary"):
            m = i.get(k)
            check(
                type(m) == dict
                and words(m.get("name"))
                and words(m.get("unit"))
                and m.get("status") in STATUS
                and "value" in m,
                "metric",
            )
            v = m["value"]
            check(
                number(v) or (v is None and m["status"] not in ("confirmed", "projected")),
                "metric value",
            )
        check(
            m.get("operator") in ("<=", ">=") and number(m.get("limit")) and "meets_limit" in m,
            "limit",
        )
        passed = m["meets_limit"]
        check(passed is None or type(passed) == bool, "pass flag")
        if m["status"] in ("confirmed", "projected"):
            check(
                passed is (v <= m["limit"] if m["operator"] == "<=" else v >= m["limit"]),
                "threshold",
            )
        if "secondary_metric" in request:
            check(
                m["name"] == request["secondary_metric"]
                and m["operator"] == request["secondary_operator"]
                and Decimal(str(m["limit"])) == Decimal(str(request["secondary_limit_pct"])),
                "request limit",
            )
    check(funded <= metrics, "funded metrics")
    for i in cells["creative_recommendations_json"]:
        check(
            "ad_variant_id" in i
            and (
                i["ad_variant_id"] is None
                or (words(i["ad_variant_id"]) and (known is None or i["ad_variant_id"] in known))
            )
            and words(i.get("element"))
            and words(i.get("proposed_change")),
            "creative",
        )
        if "source_id" in i:
            check(i["source_id"] in refs, "creative source")
    for i in cells["comparisons_json"]:
        for k in ("arms", "varied", "held_fixed"):
            check(type(i.get(k)) == list and i[k] and all(map(words, i[k])), k)
        check(len(set(i["arms"])) >= 2 and "comparison_id" in i, "arms")
        cid = i["comparison_id"]
        if i.get("status") == "analyzed":
            check(
                words(cid) and words(i.get("finding")) and (known is None or cid in known),
                "finding",
            )
            check(arms is None or arms.get(cid) == set(i["arms"]), "arm mismatch")
        else:
            check(
                i.get("status") == "proposed" and cid is None and words(i.get("decision_rule")),
                "proposal",
            )
            if {"fits_budget", "estimated_cost_usd", "available_for_test_usd"} & i.keys():
                check(
                    money(i.get("available_for_test_usd")) == balance
                    and i.get("fits_budget") is (money(i.get("estimated_cost_usd")) <= balance),
                    "test budget",
                )
            if "fits_deadline" in i:
                check(type(i["fits_deadline"]) == bool, "deadline")
    return cells


def validate_file(path, requests, contexts=None):
    seen = set()
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, strict=True)
        check(reader.fieldnames == HEADER, "header")
        for row in reader:
            key = row["case_id"]
            check(key in requests and key not in seen, "case coverage")
            validate(row, requests[key], **(contexts[key] if contexts is not None else {}))
            seen.add(key)
    check(seen == set(requests), "missing requests")
    return len(seen)
