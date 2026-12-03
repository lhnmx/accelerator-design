# Repeated min-cycle comparison — 2026-12-01

All 45 scheduled runs completed and their selected designs passed held-out
simulation. This validates the recurring execution and accounting pipeline.
It does **not** demonstrate a cycle-latency advantage for the four-agent method:
its median tied the sweep at N=16 and N=64 and was worse at N=32.

## Results

Each row contains five repetitions. Cycle entries are median [minimum, maximum].
Cost is the median configured-rate API estimate per run; local hardware tool
execution is additional work for every method.

| N | Method | Held-out passes | Cycles | Median API estimate |
|---|---|---:|---:|---:|
| 16 | Sweep | 5/5 | 2 [2, 3] | $0 |
| 16 | Single-agent | 5/5 | 2 [2, 3] | $0.3335 |
| 16 | Four-agent | 5/5 | 2 [2, 8] | $0.2859 |
| 32 | Sweep | 5/5 | 3 [2, 5] | $0 |
| 32 | Single-agent | 5/5 | 3 [3, 3] | $0.4129 |
| 32 | Four-agent | 5/5 | 4 [3, 5] | $0.3498 |
| 64 | Sweep | 5/5 | 5 [4, 8] | $0 |
| 64 | Single-agent | 5/5 | 5 [5, 5] | $0.4234 |
| 64 | Four-agent | 5/5 | 5 [5, 5] | $0.4237 |

The baseline takes N cycles. The sweep found better best-case cycle counts at
N=32 and N=64, while both agent methods were more consistent than the sweep at
N=64 in this sample. Five repetitions support a descriptive comparison, not a
statistical or general hardware-design superiority claim.

## Exhaustive reference

A separate no-API-cost sweep evaluated every distinct generated source in the
shared space: 53 at N=16, 65 at N=32 and 77 at N=64. All 195 designs passed the
development evaluator, and all three selected reference designs passed held-out
simulation. Its template/evaluator source hashes, tools, synthesis flow, baseline
measurements, evaluation settings other than seed, and resource caps match the
45-run study. The reference used commit `0714c23cb4c6469d065928fc3830ea6f8c7fc7af`
and includes the newer signed held-out format.

| N | Best feasible cycles in this source space | Cells of selected reference | Sweep runs matching cycles | Single-agent | Four-agent |
|---|---:|---:|---:|---:|---:|
| 16 | 2 | 5,710 | 4/5 | 4/5 | 4/5 |
| 32 | 2 | 10,733 | 2/5 | 0/5 | 0/5 |
| 64 | 4 | 11,757 | 2/5 | 0/5 | 0/5 |

These match counts concern latency only, not the cell-count tiebreaker. The
exhaustive reference has a larger evaluation budget than the ten-attempt arms
and is not an additional matched arm. It establishes a measured reference within
this finite template space, not an optimum over arbitrary hardware designs.

## Fixed experiment

The experiment used an isolated source snapshot at commit
`35554ef4855dabead73ed7d14eca5588190aa38f`. Dashboard and reporting changes made
during execution did not modify that snapshot.

- Three methods, three lengths (16, 32, 64), five repetitions: 45 scheduled runs.
- Up to ten charged attempts per run, six minimum distinct evaluated sources,
  and six distinct evaluations of stall patience. Repeated proposals still
  consume an attempt. The controller can stop after its evidence conditions hold.
- Goal: minimum cycle latency, then fewer generic cells on ties. The resource
  ceiling is four times the common baseline's generic cell count.
- Development seeds 33000–33004, matched across methods within a repetition.
  Method order rotates between repetitions.
- Both agent methods requested `gpt-4o`; all 1,183 returned responses reported
  `gpt-4o-2024-08-06`. Temperature was 0.2, completion cap 2,048 tokens, SDK
  retries zero. Each run had 250,000 tokens, a $1.50 estimate cap and 300 seconds.
- Accounting rates were $2.50 per million input tokens and $10 per million
  output tokens. These are recorded assumptions, not verified invoice prices.
- Every method used the same trusted template space and hardware evaluation
  settings. Agents could supply supplemental directed inputs during development.
  Selected designs were frozen before the independent held-out seed was drawn;
  held-out simulation used the same fixed suite across methods at each length,
  with no agent-supplied supplemental cases.

Single-agent uses one shared context for the sequential roles. Four-agent uses
separate bounded role contexts. Neither method controls the measurements or
acceptance criteria.

## Reliability and cost

The 30 paid runs recorded **3,830,905 tokens** and **$11.2541875 estimated API
cost**. The largest individual run used 162,091 tokens and $0.479425 estimated
cost. No run stopped on a token or dollar limit, and all reported usage reconciled
without retained uncertain reservations. Codex allowance is separate from these
API estimates.

The single-agent method produced 21 repeated-source proposals, which skipped
downstream testing/evaluation while preserving their decision cost. It also made
three rejected exploration actions referencing a non-incumbent parent. The
four-agent method had no repeated-source proposals or rejected actions, and one
early stop recommendation was overridden. There were no malformed candidate/test
outputs or diagnosis errors. These observations distinguish workflow reliability
from optimization quality.

The audit checked source and plan digests, candidate/template correspondence,
saved simulator artifacts and harness hashes, best-feasible selection replay,
per-request token/cost sums, usage-journal equality, unique response identifiers,
and held-out outcome/settings consistency. No artifacts were rewritten by the
audit.

The frozen implementation predates digest-signed held-out files, so the original
held-out digest status is explicitly `legacy_unverified`. The later audit checked
its measured evidence and recorded its SHA-256; it does not retroactively assert
that a digest existed when the file was created. Content hashes detect changes;
they do not authenticate authorship.

## Scope and reproducibility

These agents select trusted parameterized RTL rather than generate arbitrary
hardware. Deduplication is by generated source hash; different source strings can
still implement equivalent circuits. Cycles, generic cells (including registers)
and logic depth are proxies. This experiment measures neither physical chip area
nor clock frequency, and simulation is not formal proof.

[The portable JSON result](2026-12-01-min-cycles.json) includes every scheduled
run's selected architecture, metrics, cost, token count, selection digest and
the report evidence hashes. Local raw evidence is under
`build/codex-allowance-comparison/`; generated build artifacts are ignored by Git.
The reproducible comparison command and its source snapshot are preserved there
in `session.json`, `runner.py`, and `source/src`.
The refreshed exhaustive artifacts are under `build/current-exhaustive-reference/`.

To repeat the experimental design from the recorded commit and runtime, configure
the API key in the environment, then run:

```sh
uv run accelerator-design compare --team repeated-validation \
  --methods sweep single-agent four-agent --lengths 16 32 64 --repetitions 5 \
  --candidates 10 --min-candidates 6 --patience 6 --goal min-latency \
  --seed 33000 --live --provider openai --model gpt-4o \
  --tokens 250000 --dollars-per-run 1.5 --total-dollar-limit 45 \
  --input-usd-per-million 2.5 --output-usd-per-million 10 --wall-seconds 300
```

This performs paid requests with an authorized cap envelope of $45. Sampling and
provider behavior can change the results. The original held-out seed is recorded
in the JSON; the command above draws a fresh one after selection freeze.

For this small template space, the current results support using the no-API-cost
sweep as the default demo and a strong comparison baseline. The four-agent demo
shows a working controlled workflow; an optimization advantage remains unproven.
