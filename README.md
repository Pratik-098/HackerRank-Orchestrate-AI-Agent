# Campaign evidence and allocation agent

A Python decision agent that turns campaign records into a spending plan with traceable evidence. It answers three questions for each request. Which placements qualify? How much can they receive? When should funds stay unallocated?

**Private publication candidate.** This adaptation of my HackerRank Orchestrate project uses fictional notebook ads. The default run is offline. It uses hand-authored semantic labels and makes zero model calls. Competition data, worked answers and traces are excluded.

## Problem and objectives

A click is easy to observe. A shipped order can take days to confirm, and its return window can close even later. The agent must allocate a finite budget using only evidence available on the decision date. It should optimize the requested outcome, enforce each spending limit and explain rejected alternatives.

## Quick start

Use CPython 3.12 with SQLite support. Run these commands from the folder containing this README. The default workflow needs only the standard library. On Windows PowerShell, use a clean virtual environment.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --no-index -r requirements.txt
.\.venv\Scripts\python.exe -B -m agent
.\.venv\Scripts\python.exe -B -m unittest discover -s tests
~~~

With an existing Python 3.12 installation, the equivalent commands are `python -B -m agent` and `python -B -m unittest discover -s tests`. Set `--out build/second` to write to another directory.

Read [the synthetic plans](examples/expected/plans.csv) or inspect the newly generated `build/plans.csv` and `build/checks.json`. Each CSV row contains a case ID, allocations, unused dollars, metrics, creative recommendations, comparisons, evidence references and a rationale. Six fields use JSON.

## A decision you can audit

The paper ad produced 48 shipped orders on $120 of spend, compared with 30 on the same spend for the binding ad. The agent ranks paper first at $2.50 per order. Its individual cap is $55. Binding qualifies at exactly the 10% return-rate limit and receives the remaining $30 under the $85 shared placement ceiling. The campaign keeps $15 of its $100 budget.

| Fictional case | Spend | Unused | Decisive evidence |
| --- | ---: | ---: | --- |
| compare | $85 | $15 | Ad and placement limits both bind |
| pending | $0 | $70 | The settled measurement arrives after the cutoff |
| margin | $0 | $90 | One option loses money and the other exceeds the return limit |
| limited | $35 | $45 | The cheaper option fails the return limit |
| Total | $120 | $220 | Four independent budgets |

These are deterministic regression examples. They measure neither model accuracy nor expected campaign performance.

## Architecture and agent workflow

~~~mermaid
flowchart TD
    J[Original synthetic JSON] --> D[Build eight temporary SQLite stores and briefs]
    D --> E[Read-only evidence at cutoff]
    E --> M[Metrics and experiment assessment]
    M --> R[Semantic review]
    F[Hand-authored labels by default] --> R
    L[Optional local Ollama] -.-> R
    R --> C[Source checks and contract constraints]
    M --> C
    C --> O[Allocate or hold in integer cents]
    O --> V[Validate plan and independently check spending]
    V --> W[Construct and serialize plans]
    W --> A[Reopen CSV and reconcile evidence and metrics]
    A --> B[Validated CSV and JSON summary]
~~~

### Evidence engine

The loader attaches SQLite stores in read-only mode. It links ad variants, delivery, outcomes, secondary measurements, limits, scopes and experiment arms. It preserves pending values and links conclusions to record IDs. The synthetic video table is empty. The example uses text only.

### Decision engine

Python computes objective metrics and checks measured return rates against the brief. A Wilson interval describes sampling uncertainty. The context-aware policy applies additional bounds when required. Semantic review classifies intent against a source span. Python enforces authorization, exclusions and budgets. The optimizer ranks supported yields under caps or considers feasible fixed bookings. Funds can remain unused. Historical rates used for projections may change.

### Validation and evaluation

A second accounting path checks the plan. After serialization the CLI checks IDs, references and structured fields, compares decoded CSV rows to the in-memory rows and reconciles metrics. Unresolved plans fail the run. A failed run may leave an earlier output in place, so check the process exit code. Tests cover invalid responses, pending evidence, experimental validity, financial edge cases and byte-level regression. See [verification](docs/testing.md).

## Technology and layout

Python 3.12, SQLite, CSV, JSON, fractions, decimal arithmetic and unittest form the offline stack. The optional local model interface uses HTTP with structured responses.

- `agent/` contains the CLI, evidence tools, decision policy and evaluator.
- `examples/` contains fictional inputs, semantic fixtures and expected outputs used by tests.
- `tests/` contains unit, adversarial and integration tests.
- `docs/` contains [architecture](docs/architecture.md), [inventory](docs/manifest.md) and [publication guidance](docs/publication.md).

## Competition achievement

**HackerRank Orchestrate December 2026 · Are the Campaigns Working?**
Author-reported global rank **560 of 4,459 participants** (approximately **top 12.6%**). This placement belongs to the original competition entry. The standalone demonstration uses four newly written examples.

## Limitations and next steps

The parser recognizes a limited vocabulary of contract terms. The optimizer assumes linear historical yield within supported limits. Neither historical compliance nor a measured association guarantees a future outcome. The fixture labels depend on exact inputs. A changed prompt or case requires reviewed labels or a local inference run. Future work includes expanding independent synthetic scenarios, measuring intent errors on unseen text and modeling diminishing returns.

## Author

Individual project by the repository owner, developed with AI coding assistance. Publication remains pending confirmation of the competition rules. No license is granted for third-party materials.
