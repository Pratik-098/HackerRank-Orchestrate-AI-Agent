"""Run the synthetic portfolio example in a disposable input directory."""

import argparse
import csv
import json
import os
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from agent.demo_data import EXAMPLE, build


def execute(output, live=False):
    from agent.evaluate_output import verify
    from agent.evidence import Evidence, rows
    from agent.generate import predict
    from agent.output_schema import HEADER, validate_file
    from agent.semantic import Reviewer
    from agent.trace_review import Replay

    requests = rows("requests.csv")
    if live:
        model = Reviewer(offline=False)
        model.cache = output / "local-model"
    else:
        model = Replay(EXAMPLE.with_name("labels.jsonl"))
    records = []
    contexts = {}
    checks = {}
    totals = Counter()
    with Evidence() as db:
        for key, request in requests.items():
            row, ctx, case, plan = predict(db, request, model)
            records.append(row)
            contexts[key] = ctx
            checks[key] = (case, plan)
    if not live and next(model.stream, None) is not None:
        raise ValueError("Unexpected additional synthetic labels")
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as temp:
        file = Path(temp) / "plans.csv"
        with file.open("w", newline="", encoding="utf8") as stream:
            writer = csv.DictWriter(stream, fieldnames=HEADER, lineterminator="\n")
            writer.writeheader()
            writer.writerows(records)
        validate_file(file, requests, contexts)
        with file.open(encoding="utf8", newline="") as stream:
            saved = list(csv.DictReader(stream))
        if saved != records:
            raise ValueError("Serialization mismatch")
        for row in saved:
            key = row["case_id"]
            totals.update(verify(row, requests[key], contexts[key], *checks[key]))
        file.replace(output / file.name)
    counters = dict(model.stats)
    if not live:
        counters["fixture_steps"] = counters.pop("replayed")
    report = dict(
        data="synthetic",
        mode="ollama" if live else "hand-authored labels",
        model_usage=counters,
        checks=dict(totals),
    )
    (output / "checks.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8", newline="\n")
    print(json.dumps(report, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("build"))
    parser.add_argument(
        "--ollama", action="store_true", help="Use local gemma3:4b with a per-output cache"
    )
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        build(Path(folder))
        # Select the temporary store before importing the evidence adapter.
        os.environ["CAMPAIGN_DATA"] = folder
        execute(args.out, args.ollama)


if __name__ == "__main__":
    main()
