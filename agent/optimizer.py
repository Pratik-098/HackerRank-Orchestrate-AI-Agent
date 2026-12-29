"""Optimize linear observed yields under nested caps or enumerate exclusive quotes."""

from collections import Counter
from fractions import Fraction

from agent.constraints import cents, protected_status
from agent.contracts import as_allocations, feasible_sets, worst_case


def score(candidate, terms):
    m = candidate["metrics"]
    yield_rate = Fraction(m["outcomes"], cents(m["spend"]))
    price = candidate["price"] if terms["block"] else None
    if terms["block"] and (not price or price > terms["budget"]):
        return 0
    volume = int(price * yield_rate) if price else yield_rate
    if terms["objective"] == "net_value":
        margin = Fraction(str(candidate["unit"])) - Fraction(str(terms["incentive"]))
        return volume * margin * 100 - (price or 1)
    if terms["objective"] == "cost_per_outcome" and price:
        return Fraction(volume, price)
    return volume


def optimize(terms):
    if terms["unresolved"] or terms.get("rollout_hold"):
        return []
    if terms.get("fixed"):
        best = max(
            terms["fixed"]["feasible"], key=lambda x: (x["outcomes"], -x["cost"]), default=None
        )
        terms["selection"] = best
        return as_allocations(best) if best else []
    ranked = []
    for c in terms["candidates"]:
        if c["reasons"] or not c["cap"]:
            continue
        m = c["metrics"]
        value = score(c, terms)
        if value <= 0:
            continue
        # Prefer tighter protected evidence and a reviewed arm only on a yield tie.
        low, high = m["interval95"] or (0, 100)
        ranked.append((value, low - high, c.get("reviewed", False), m["delivery_id"], c))
    remaining = terms["budget"]
    room = terms["caps"].copy()
    shared = terms.get("shared")
    pool = shared["cents"] if shared else 0
    result = []
    for value, _, _, _, c in sorted(ranked, reverse=True):
        m = c["metrics"]
        sid = m["scope_id"]
        amount = min(remaining, room[sid], c["cap"])
        joint = shared and m["ad_id"] in shared["ads"]
        if joint:
            amount = min(amount, pool)
        if terms["block"]:
            if not c["price"] or c["price"] > amount:
                continue
            amount = c["price"]
        if amount:
            result.append(
                dict(ad_variant_id=m["ad_id"], scope={"scope_id": sid}, allocation_usd=amount / 100)
            )
            room[sid] -= amount
            remaining -= amount
            if joint:
                pool -= amount
            if terms["block"] or not remaining:
                break
    return result


def validate(terms, allocations, unused):
    spent = Counter()
    shared = terms.get("shared")
    joint = 0
    seen = set()
    if allocations and (
        terms["unresolved"] or terms.get("rollout_hold") or terms["block"] and len(allocations) > 1
    ):
        raise ValueError("Unresolved or exclusive booking")
    if allocations and terms.get("fixed"):
        fixed = terms["fixed"]
        if not any(
            as_allocations(s) == allocations
            for s in feasible_sets(fixed["options"], terms, fixed["market_limit"])
        ):
            raise ValueError("Unapproved combination")
    for a in allocations:
        sid = a["scope"]["scope_id"]
        key = (a["ad_variant_id"], sid)
        matches = [
            c
            for c in terms["candidates"]
            if (c["metrics"]["ad_id"], c["metrics"]["scope_id"]) == key
        ]
        if len(matches) != 1 or key in seen or sid not in terms["caps"]:
            raise ValueError("Unknown, duplicate or ambiguous placement")
        seen.add(key)
        c = matches[0]
        m = c["metrics"]
        amount = cents(a["allocation_usd"])
        if terms.get("conservative") and protected_status(m) != "compliant":
            raise ValueError("Insufficient protected evidence")
        bounds = worst_case(terms["terms"], m) if c.get("bounds") else None
        allowed = m["meets_limit"] is True or (
            m["secondary_status"] == "pending"
            and bounds
            and bounds["passes"]
            and terms.get("policy") == "C"
        )
        if not m["eligible"] or not allowed or c["reasons"] or score(c, terms) <= 0:
            raise ValueError("Unsupported evidence")
        if not 0 < amount <= c["cap"] or terms["block"] and amount != c["price"]:
            raise ValueError("Invalid booking amount")
        spent[sid] += amount
        if shared and key[0] in shared["ads"]:
            joint += amount
            if joint > shared["cents"]:
                raise ValueError("Shared ad cap exceeded")
        if spent[sid] > terms["caps"][sid]:
            raise ValueError("Placement cap exceeded")
    if sum(spent.values()) + cents(unused) != terms["budget"]:
        raise ValueError("Budget mismatch")
