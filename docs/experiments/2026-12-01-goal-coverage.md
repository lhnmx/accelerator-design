# Three-objective comparison — 2026-12-01

All 27 scheduled runs are accounted for, with 26 valid held-out selections.
One minimum-cell single-agent run ended after three invalid repair-parent
choices and kept its infeasible baseline. The failure is included in the
reported denominator and costs; it was not replaced or rerun.

These results extend the [45-run cycle comparison](2026-12-01-min-cycles.md)
with the other three dashboard objectives at N=16. They are separate experiments
using a newer frozen implementation, not additional repetitions of that study.

## Results

Each row has three scheduled repetitions. Goal values are median [minimum,
maximum] among valid selections. Lower is better. API cost is the median over
all scheduled runs, including the failed run.

| Objective | Method | Valid selections | Goal value | Median API estimate |
|---|---|---:|---:|---:|
| Cells, cycles ≤ 4 | Sweep | 3/3 | 3,812 [3,812, 3,960] | $0.0000 |
| Cells, cycles ≤ 4 | Single-agent | 2/3 | 3,396 [3,396, 3,396] | $0.4140 |
| Cells, cycles ≤ 4 | Four-agent | 3/3 | 3,812 [3,812, 3,847] | $0.3704 |
| Cycles × depth | Sweep | 3/3 | 124 [124, 148] | $0.0000 |
| Cycles × depth | Single-agent | 3/3 | 165 [140, 165] | $0.3632 |
| Cycles × depth | Four-agent | 3/3 | 180 [144, 384] | $0.3048 |
| Cycles × cells | Sweep | 3/3 | 13,024 [12,668, 17,289] | $0.0000 |
| Cycles × cells | Single-agent | 3/3 | 16,695 [15,388, 16,905] | $0.3069 |
| Cycles × cells | Four-agent | 3/3 | 19,976 [11,420, 19,976] | $0.2871 |

For minimum cells under a four-cycle ceiling, the two successful single-agent
runs found fewer cells than the sweep and four-agent medians, but its third run
failed to find a valid selection. Reporting only its successful runs would hide
that reliability tradeoff. Every valid minimum-cell selection took four cycles.

For the cycles × depth objective, the sweep had a lower median than either agent
method. This is a dimensionless proxy, not nanoseconds or achievable frequency.
For the balanced objective, the table reports cycles × generic cells. Three
repetitions on one vector length do not establish general method superiority.

## Frozen protocol and accounting

The plan predeclared all three goals before execution. All runs used the same
isolated implementation at `0714c23cb4c6469d065928fc3830ea6f8c7fc7af` with digest
`f6fe3fd4d3e5f4096ebff869f663fbe69dcef702cd953fb5a61785b4952ecfdd`. Later recovery and dashboard changes did not enter these
experiments.

- N=16; sweep, single-agent and four-agent; three repetitions per goal.
- At most ten charged candidate attempts, minimum six distinct evaluations,
  and six distinct evaluations of stall patience. Method order rotates.
- Common baseline resource ceiling: four times its generic cell count.
  Minimum cells additionally requires latency ≤ 4; the other goals have no
  additional cycle ceiling.
- Development seeds: 44000–44002 (cells), 45000–45002 (cycles × depth),
  46000–46002 (cycles × cells), matched by repetition across methods.
- Each paid run requested `gpt-4o`, with 250,000 tokens, $1.50 configured-rate
  ceiling and 300 seconds. Completion cap: 2,048 tokens; temperature: 0.2;
  SDK retries: zero. The predeclared total cap was $27 across 18 paid runs.
- Frozen selections were tested on independent held-out seeds without
  agent-supplied supplemental cases. All three reports have verified outcome
  digests and measured held-out settings. Hashes detect changes, not authorship.

The suite recorded **2,057,036 tokens**, **688 returned model
requests**, and **$5.8436600 estimated API cost**. All responses
reported `gpt-4o-2024-08-06`. Usage journals matched final run accounting; no
uncertain reservation or token/dollar budget stop was observed. Prices are the
recorded $2.50/million input and $10/million output assumptions, not invoice data.
Codex allowance is separate.

There were 3 repeated-source proposals, 6
rejected actions, 0 malformed candidate/test outputs,
0 diagnosis errors, and 2
overridden early-stop recommendations. Repeated proposals still consume attempts
and keep their inference charges.

## Failure and continuation

The failed minimum-cell run evaluated a candidate that missed the cycle ceiling.
Its next three repair actions referenced the baseline hash instead of that
candidate's repairable hash. The controller rejected them and stopped at the
configured limit. Its retained baseline passed held-out arithmetic simulation
but took 16 cycles, so it is excluded from valid design metrics.

The batch wrapper initially treated any nonzero goal exit as a hardware failure.
After confirming complete evidence and known usage, the wrapper was corrected to
retain `invalid_action_limit` as a counted model outcome and run only the two
remaining predeclared goals. Original completion records and all minimum-cell
artifacts were preserved. The overall nonzero outcome remains recorded because
one scheduled run failed.

The later recovery fix (`005d4de`) supplies the exact legal parent choices and
rejection feedback on the next model decision. Offline tests demonstrate that
feedback reaches both agent modes and clears after recovery; these frozen
comparisons do not measure the fix's effect on live success rates.

## Evidence and demo

[The portable JSON](2026-12-01-goal-coverage.json) contains all 27 outcomes,
selected architectures, metrics, token/cost records, settings, source identity,
and audit/manifest/outcome hashes. The audit replayed best feasible selection,
checked source/template and saved measurement correspondence, verified harness
hashes, reconciled request token/cost totals with journals, and checked unique
response identifiers and independent held-out settings.

Local ignored artifacts are under `build/goal-coverage-comparison/`: the original
`coverage-plan.json`, `source/src`, per-goal runs, audits, original completion,
and the separately recorded decision to continue the remaining goals.

After pulling, start `uv run python dashboard/server.py`, choose **Compare
methods**, then **Published summaries → 2026-12-01-goal-coverage**. No API key or
raw build files are needed to view it. The published view explicitly distinguishes
a committed summary from locally reverified evidence. Local raw experiments,
when present, remain available under **Local evidence**.

The agents choose parameterized trusted RTL. Generic cells and logic depth are
synthesis proxies; neither these tests nor the schematic demonstrates physical
chip area, silicon timing, or formal equivalence.
