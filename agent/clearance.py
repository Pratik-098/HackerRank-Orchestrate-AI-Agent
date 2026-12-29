"""Ground mandatory placement features in exact copy and content-addressed observations."""

import hashlib
import json
import re
from functools import lru_cache

from agent.evidence import DATA


@lru_cache(maxsize=128)
def notes(path, mtime):
    if not (DATA / "observations.json").is_file():
        return []
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return [
        x
        for x in json.loads((DATA / "observations.json").read_text(encoding="utf8"))
        if x["sha256"] == digest
    ]


def observed(ad, d):
    windows = [(s["segment_start_ms"], s["segment_end_ms"]) for s in d["video_segment_metrics"]]
    for asset in ad["media"]:
        path = DATA / asset["path"]
        if not path.is_file():
            continue
        for note in notes(path, path.stat().st_mtime_ns):
            stamp = note["seconds"]
            if stamp is None or not windows or any(lo <= stamp * 1000 < hi for lo, hi in windows):
                yield dict(note, path=asset["path"], windows_ms=windows)


def check(question, ad, d, limit):
    """Require evidence for declared placement rules. Unknown approvals stay blocked."""
    term = limit.get("reason", "")
    if "placement approval requires" in question.lower():
        term = question
    if not re.search(
        r"placement approval requires|clearance|must (?:show|feature|display)|artwork must|sign-off|handoff|caption-only|talent window|silent graphic",
        term,
        re.I,
    ):
        return None
    facts = list(observed(ad, d))
    required = re.findall(r'(?i)must (show|display) "([^"]+)"', term)

    def matches(kind, phrase):
        if kind.lower() == "display":
            return phrase.casefold() in (ad["ad_copy"] or "").casefold()
        return any(phrase.casefold() in f["observation"].casefold() for f in facts)

    ok = bool(required) and all(matches(*rule) for rule in required)
    return dict(
        pass_check=ok,
        condition=term,
        source=limit.get("limit_id", "request"),
        observations=facts,
        original_copy=ad["ad_copy"],
        cta=ad["cta"],
    )
