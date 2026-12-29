"""Build a prediction from a request and a model adapter."""

from pathlib import Path

from agent.decision import decide
from agent.dry_run import independent_check, require
from agent.predictions import abstention, construct
from agent.validate import sources

ROOT = Path(__file__).resolve().parent


def context(case, p):
    return dict(
        known=set(sources(case)) | set(sources(p["reference_only"])),
        eligible_pairs={(x["ad_id"], x["scope_id"]) for x in case["deliveries"]},
        arms={e["comparison_id"]: set(e["arms"]) for e in p["experiments"]},
    )


def predict(db, r, model):
    if db.clients[r["campaign_id"]].casefold() == "restricted":
        return abstention(r), dict(abstain=True), None, None
    case = db.case(r)
    p = decide(db, r, model, policy="C")
    require(p["status"] in ("proposed", "hold"), r["case_id"] + " unresolved")
    independent_check(case, p)
    return construct(case, p), context(case, p), case, p
