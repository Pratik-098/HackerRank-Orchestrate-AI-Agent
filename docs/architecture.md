# Architecture notes

## Input boundary

Run the CLI in a new process. The entry point creates a temporary directory, builds the fixture and sets CAMPAIGN_DATA before the evidence module initializes. It removes temporary inputs on exit. Each ad tuple in campaigns.json contains theme, clicks, shipped orders, adverse events, measured population and individual spending cap. A null measurement stays unknown. The pending case includes a later report dated March 18, 2025. The decision cutoff is March 15.

## Control flow

1. The CLI calls generate.predict per request. Evidence.case assembles the historical view. The restricted sentinel exits before normal planning.
2. decision.decide combines interpretation, experiment assessment and reviewed semantic labels. A fixture supplies intent, source span, creative factor and an independent classification. Replay checks ordering, model identity and request fingerprints. Neither label file nor model selects amounts. The CLI never loads examples/expected.
3. metrics.analyze calculates cost per outcome as spend divided by confirmed outcomes when defined. The protected rate uses its own measured population. Net value deducts spend and incentive costs from signed contributions. The policy separates missing, pending and settled evidence.
4. optimizer.optimize uses integer-cent limits and rational yields. Exclusive and fixed contracts have separate feasibility rules. Unsupported constraints can prevent a plan. A proposed experiment is separate from committed spend.
5. The optimizer validates its output. dry_run.independent_check audits the source limits. predictions.construct builds the structured row. output_schema and evaluate_output check serialization, coverage and metrics before replacing plans.csv.

## Optional model adapter

With Ollama already serving gemma3:4b locally on port 11434, run `python -B -m agent --ollama --out build/live`. This opt-in path sends the synthetic evidence to localhost and uses a local-model cache in the output directory. Inspect checks.json for actual calls and failures. Use a new output path for a cold cache. Live outputs may differ. The fixture stores hand-authored classifications under the same model identifier to test the interface. It provides no evidence of inference.

The separate media helper in reasoning.py can inspect images or sampled video frames with the optional packages in requirements-vision.txt and a compatible local model. It is outside the notebook CLI. No media, live model or remote service is needed for regression testing.
