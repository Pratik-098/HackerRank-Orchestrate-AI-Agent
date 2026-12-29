# Test and demonstration report

Windows, CPython 3.12.14. The commands in the README were exercised in a disposable directory with only agent, tests, examples and requirements.txt. The installed Python executable was selected directly in place of the Windows py launcher. Timings are observations from one run.

| Step | Wall seconds | Exit |
| --- | ---: | ---: |
| Create virtual environment | 13.983 | 0 |
| Install requirements with pip --no-index | 3.373 | 0 |
| python -B -m agent | 1.362 | 0 |
| python -B -m unittest discover -s tests | 3.583 | 0 |

**68 executed, 68 passed, 0 failed, 0 errors, 0 skipped.** unittest reported 2.669 seconds within the process. The 59 adapted tests cover adversarial, calibration, prediction and release behavior. Nine additional acceptance tests cover the generated files, offline mode, two spending limits, cutoff, negative contribution, protected rate, mismatched fixture identity, synthetic flag and read-only SQLite access. The integration test starts another Python process with site packages disabled.

## Demonstration record

Eight databases are created inside a temporary input directory. The loader sees seven ad variants in four cases. Two plans spend $120 in total across three placements. Two hold all funds. The combined unused balance is $220. The checker counted seven metric entries, three forecasts and 46 evidence references. One comparison was analyzed and one proposed test still requires evidence. Eight synthetic semantic steps ran with zero model calls. References are checked against the generated records. There is no independent claim of narrative accuracy.

The CLI returned zero on two further runs with environment overrides and site packages disabled. Both generated files matched the [CSV](../examples/expected/plans.csv) and [JSON](../examples/expected/checks.json) snapshots byte for byte. These snapshots are outputs from the synthetic pipeline and are useful for detecting changes. The direct assertions on caps, settlement and rejected alternatives provide separate checks. The demo is not a re-evaluation of competition cases. Live inference and optional media packages were outside this verification.

## Reproduce

From the project root run the README commands. To compare another run on Windows, run the following.

~~~powershell
.\.venv\Scripts\python.exe -B -m agent --out build/second
if ($LASTEXITCODE -ne 0) { throw "Demo failed" }
foreach ($name in 'plans.csv','checks.json') {
    if ((Get-FileHash "build/second/$name").Hash -ne (Get-FileHash "examples/expected/$name").Hash) { throw "Mismatch in $name" }
}
~~~
