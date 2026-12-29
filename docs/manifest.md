# Candidate file inventory

All distributed paths are listed below. The ignored build directory contains locally generated plans.csv and checks.json.

~~~text
HackerRank-Orchestrate-AI-Agent/
    .gitattributes
    .gitignore
    agent/
        __init__.py
        __main__.py
        calibration.py
        clearance.py
        constraints.py
        contracts.py
        decision.py
        demo_data.py
        dry_run.py
        evaluate_output.py
        evidence.py
        experiments.py
        feasibility.py
        generate.py
        intent_check.py
        metrics.py
        optimizer.py
        output_schema.py
        predictions.py
        reasoning.py
        semantic.py
        support.py
        trace_review.py
        validate.py
    docs/
        architecture.md
        manifest.md
        publication.md
        testing.md
    examples/
        campaigns.json
        expected/
            checks.json
            plans.csv
        labels.jsonl
    README.md
    requirements-vision.txt
    requirements.txt
    tests/
        __init__.py
        test_adversarial.py
        test_calibration.py
        test_demo.py
        test_predictions.py
        test_release.py
~~~

## Source inventory

| Module | Responsibility |
| --- | --- |
| agent/__init__.py | Package marker |
| agent/__main__.py | Offline CLI, temporary input lifecycle and CSV round trip |
| agent/calibration.py | Interpret authorization and context-aware limits |
| agent/clearance.py | Check approval conditions against copy and observation records |
| agent/constraints.py | Parse objectives, prices, caps and protected measurements |
| agent/contracts.py | Evaluate fixed bookings, combinations and worst cases |
| agent/decision.py | Coordinate semantic review, experiments, planning and explanations |
| agent/demo_data.py | Build synthetic SQLite tables, briefs and requests |
| agent/dry_run.py | Independent financial and eligibility checks |
| agent/evaluate_output.py | Reconcile metrics and serialized decisions, compare supplied references |
| agent/evidence.py | Read-only historical retrieval, joining and media indexing |
| agent/experiments.py | Assess historical arm comparability and randomized assignment |
| agent/feasibility.py | Evaluate prospective experiment slots and conditions |
| agent/generate.py | Connect one request to the planner and its validation context |
| agent/intent_check.py | Independent authorization classification |
| agent/metrics.py | Outcome economics, intervals, funnel rates and comparisons |
| agent/optimizer.py | Rank yields, select bookings and validate spending |
| agent/output_schema.py | Validate CSV, JSON, accounting and identifiers |
| agent/predictions.py | Build forecasts, evidence-backed narratives and structured rows |
| agent/reasoning.py | Local HTTP model interface, schema checks, caching and optional frame sampling |
| agent/semantic.py | Classify intent using source spans |
| agent/support.py | Select contextual records and citations |
| agent/trace_review.py | Verify and replay semantic labels |
| agent/validate.py | Collect eligible evidence identifiers |
| tests/__init__.py | Package marker |
| tests/test_adversarial.py | Invalid evidence, model and financial cases |
| tests/test_calibration.py | Threshold policies and contract interpretation |
| tests/test_demo.py | Offline integration, snapshots and read-only store checks |
| tests/test_predictions.py | Structured predictions, forecasts and narrative regression |
| tests/test_release.py | Schema, feasibility and release constraints |

See [publication review](publication.md) for exclusions. All examples, including the outputs, come from the synthetic notebook exercise.
