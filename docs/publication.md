# Publication review

**Local review only.** No license or public disclosure authorization has been established for this edition. The [HackerRank Community and Candidate Terms](https://www.hackerrank.com/about-us/terms-of-service) distinguish platform materials and user contributions in sections 4 and 5. Retaining rights in a contribution alone does not establish permission to disclose a contest solution. The [Orchestrate overview](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate) describes the program. I could not verify a specific post-event disclosure rule for the [December edition](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26). The original checkout supplied no general redistribution license.

Before uploading any code, obtain confirmation covering participant-written solution code, adapted tests, interface field names and the timing of release. Review any applicable event agreement and embargo. Keep the folder and ZIP offline until permission and the owner's separate approval are in hand. Select a license only for materials you have authority to license.

## Exclusions

- All original dataset and data directories, SQLite stores, briefs, ads, media, private inputs, worked examples, reference outputs and templates are omitted for rights and confidentiality reasons. Fictional inputs and hand-authored semantic labels replace them.
- The original README, problem statement, output guide, AGENTS.md, SUBMISSION.md and logging instructions are organizer materials. This README and docs are new.
- code.zip, output.csv, chat_transcript.zip, log.txt, rollout files, agent traces, conversations, cache directories, evaluation artifacts, phase reports, observations.json and reproduction workspaces contain internal records, participant details or competition-specific information.
- Original main.py and explore.py depend on competition inputs. audit_reviews.py, audit_media.py, audit_regression.py, evaluate_decisions.py, phase4.py, release.py and semantic_benchmark.py are private analysis workflows. The original test_engine.py and test_decisions.py suites require unavailable fixtures. The portfolio adapts four portable suites and adds a standalone CLI, generator and integration tests. Original packaging tools serve the submission only.
- No original Git history, models, vendored libraries, installed dependencies, authentication configuration, local environment files, generated build folder or machine paths belong in the package. The original campaign-specific observation mappings were removed. No third-party source library is bundled.

## GitHub configuration after permission

- Name — HackerRank-Orchestrate-AI-Agent
- Description — Python agent for evidence-backed campaign allocation with read-only SQLite retrieval, budget constraints and reproducible offline evaluation.
- Topics — python, sqlite, ai-agents, decision-support, constraint-optimization, unittest, reproducibility, ollama
- Visibility — private after clearance and approval. Review again before switching to public.

Extract the candidate ZIP outside the competition checkout. Open PowerShell in its extracted parent directory. These commands require Git and the authenticated GitHub CLI. Inspect the staged list before committing. Stop if any file falls outside the manifest or any check fails.

~~~powershell
Set-Location -LiteralPath .\HackerRank-Orchestrate-AI-Agent
git init -b main
git add -- .gitattributes .gitignore README.md requirements.txt requirements-vision.txt agent docs examples tests
git diff --cached --name-only
git diff --cached --check
git commit -m "Add evidence-based campaign planner and offline regression suite"
gh auth status
gh repo create HackerRank-Orchestrate-AI-Agent --private --source=. --remote=origin --push --description "Python agent for evidence-backed campaign allocation with read-only SQLite retrieval, budget constraints and reproducible offline evaluation."
gh repo edit --add-topic python,sqlite,ai-agents,decision-support,constraint-optimization,unittest,reproducibility,ollama
~~~

## Resume bullets

- Built a Python agent that joins eight read-only SQLite databases and tracks reporting cutoffs, pending outcomes and evidence references for campaign decisions.
- Integrated structured local model review with Python enforcement of spending caps, contract eligibility and integer-cent budget reconciliation.
- Developed an offline campaign simulator and a 68-test suite covering allocation constraints, adversarial inputs and byte-for-byte output regression.
