"""Assess each experiment separately, with no automatic causal declarations."""

import re

from agent.metrics import compare, comparison_arms


def randomized(description):
    text = description.casefold()
    negative = r"\b(no|not|without|never|non|pseudo|violated|unknown|unclear|failed|expansion|replenished|overlap|contaminated)\b"
    return bool(
        re.search(
            r"\b(at random|randomi[sz]ed share|randomly assigned|randomi[sz]ed assignment)\b", text
        )
        and not re.search(negative, text)
    )


def assess(case):
    results = []
    for test, arms in comparison_arms(case).items():
        rows = [r for group in arms.values() for r in group]
        designs = [r["design"] for r in rows]
        ms = [r["metrics"] for r in rows]
        issues = []
        if len(arms) != 2:
            issues.append("missing or extra arm")
        if any(len(group) != 1 for group in arms.values()):
            issues.append("multi-delivery arm needs pooling review")
        if len({m["delivery_id"] for m in ms}) != len(ms):
            issues.append("overlapping delivery")
        if not all(randomized(x["assignment_method"]) for x in designs):
            issues.append("random assignment unverified")
        for key in ("audience", "channel", "platform", "scope_id", "date", "window", "definition"):
            if len({m[key] for m in ms}) > 1:
                issues.append("different " + key)
        if any(m["rate"] is None or m["primary"] is None for m in ms):
            issues.append("incomplete metrics")
        if any(
            min(m["numerator"], m["denominator"] - m["numerator"]) < 5
            for m in ms
            if m["rate"] is not None
        ):
            issues.append("sparse protected counts")
        diff = compare(*ms) if len(ms) == 2 and len(arms) == 2 else {}
        if diff.get("status") == "insufficient":
            issues.append("incompatible comparison")
        if issues:
            diff.pop("independent_difference95", None)
        interval = diff.get("independent_difference95")
        signal = None
        if interval and not issues:
            signal = interval[0] > 0 or interval[1] < 0
        results.append(
            dict(
                comparison_id=test,
                arms=arms,
                issues=issues,
                difference=diff,
                secondary_signal=signal,
                primary_significance="unknown",
                finding="Observed arms only. No isolated causal winner established.",
                changed=[x["changed_element"] for x in designs],
                fixed=[x["held_fixed"] for x in designs],
            )
        )
    return results
