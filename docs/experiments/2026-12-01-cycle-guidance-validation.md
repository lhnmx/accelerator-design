# Live cycle-guidance validation — 2026-12-01

Both N=32 agent runs selected feasible three-cycle designs and passed independent
held-out simulation. This checks live compatibility of `compact-cycle-options-v4`,
which supplies the lane counts that can meet a cycle ceiling for each pipeline
setting. It does not establish improved success rates or optimization quality.

| Method | Valid selections | Generic cells | Attempts | Duplicate proposals | Estimated API cost |
|---|---:|---:|---:|---:|---:|
| Single-agent | 1/1 | 10,980 | 10 | 3 | $0.5115025 |
| Four-agent | 1/1 | 10,724 | 9 | 0 | $0.5099375 |

The two runs used 363,759 tokens across 82 returned responses, totaling $1.02144
at the configured rates of $2.50/million input and $10/million output tokens.
All responses reported `gpt-4o-2024-08-06`. There were no rejected actions,
invalid role outputs, diagnosis errors, budget stops or unknown-usage reservations.
Costs are estimates, not invoice charges or Codex allowance.

## What the guidance does and does not do

For N=32 and a four-cycle ceiling, the template contract permits lanes
`[8, 16, 32]` without pipelining and `[16, 32]` with pipelining. These lists are
planning calculations, not measurements or predictions of synthesized cells.
They matched all 195 saved exhaustive measurements at ceilings of 1, 2 and 4
cycles, for 585 checked combinations. That check reused existing measurements;
it did not run new hardware evaluations.

The guidance remains advisory. The single-agent run proposed three combinations
outside these cycle lists among ten attempts; the four-agent run proposed one
among nine. The controller retained those attempts and applied normal simulation,
synthesis, duplicate detection and feasibility checks. Both selected designs
used 16 lanes, pipelining and shift-register storage. The single-agent selection
used a tree with behavioral adders; the four-agent selection used carry-save adders.

The earlier [action-schema validation](2026-12-01-action-schema-validation.md)
retains its two infeasible selections. This follow-up used a different seed and
implementation, with one run per mode. It is not a matched causal comparison,
and its two successes do not erase the earlier outcomes.

## Protocol and evidence

Source commit: `4fffc2c0408cfe6900c5b6d972159086e6e972e0`.
Implementation digest: `1a3618dad7b5d3adea99620be8aed9a33cee0abe1b7ea4961a1f32aab4917717`.
The plan was recorded before paid requests. It used minimum cells at N=32,
a four-cycle ceiling and 4× baseline cell cap, seed 50000, ten maximum attempts,
six minimum distinct evaluations and six-evaluation stall patience. Each run
had 250,000 tokens, a $1.50 estimate cap and 300 seconds; the total cap was $3.

Selection was frozen before held-out simulation. The audit checked source and
measurement correspondence, selection replay, per-request cost/token arithmetic,
journal equality, response uniqueness, outcome digests and independent test settings.
[The portable JSON](2026-12-01-cycle-guidance-validation.json) contains both runs,
architectures, settings and evidence hashes. Raw local evidence and frozen source
are under `build/cycle-guidance-validation/`. The dashboard exposes the portable
report under **Compare methods → Published summaries**.

To repeat with the recorded source/runtime and an API key in the environment:

```sh
uv run accelerator-design compare --team cycle-guidance-validation \
  --methods single-agent four-agent --lengths 32 --repetitions 1 \
  --candidates 10 --min-candidates 6 --patience 6 \
  --goal min-area --target-latency 4 --seed 50000 \
  --live --provider openai --model gpt-4o --tokens 250000 \
  --dollars-per-run 1.5 --total-dollar-limit 3 \
  --input-usd-per-million 2.5 --output-usd-per-million 10 --wall-seconds 300
```

This makes paid requests and draws a fresh held-out seed after selection.
Sampling and provider behavior can change the results. Generic cell counts,
cycles and logic depth remain proxies, not physical chip-area or timing results.
