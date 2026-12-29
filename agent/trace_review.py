"""Replay the classification stage of a recorded run. No decisions or metrics are read."""

import json

from agent.semantic import LABELS, Reviewer


class Replay(Reviewer):
    def __init__(self, path):
        super().__init__(offline=True)
        self.stats["replayed"] = 0
        self.stream = iter(path.read_text(encoding="utf8").splitlines())

    def review(self, case, scores):
        entry = json.loads(next(self.stream))
        if entry["case_id"] != case["request"]["case_id"] or entry["model"] != self.model:
            raise ValueError("Semantic trace out of order")
        first, second = entry["payload_sha256"]
        self.replay_steps = [
            (first, {key: entry[key] for key in ("intent", "span", "factor")}),
            (second, dict(code="ABCDEFG"[LABELS.index(entry["independent_intent"])])),
        ]
        result = super().review(case, scores)
        if self.replay_steps:
            raise ValueError("Incomplete semantic review")
        return result
