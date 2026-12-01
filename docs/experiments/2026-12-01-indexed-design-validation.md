# Live indexed-design validation — 2026-12-01

All six runs completed. Five selections met the constraints and passed held-out
simulation; the N=64 four-agent run stopped without a feasible design. Across
55 evaluated proposals there were no within-run repeats, rejected actions, invalid
role outputs or diagnosis errors. This is a compatibility check, not evidence
of general optimization superiority or a causal success-rate improvement.

## Results

| N | Method | Valid selection | Selected cycles | Selected generic cells | Attempts | Estimated API cost |
|---:|---|---:|---:|---:|---:|---:|
| 16 | single-agent | Yes | 4 | 3,847 | 10 | $0.4503250 |
| 16 | four-agent | Yes | 4 | 3,847 | 10 | $0.4532775 |
| 32 | single-agent | Yes | 4 | 7,096 | 10 | $0.5575750 |
| 32 | four-agent | Yes | 3 | 10,724 | 10 | $0.5756300 |
| 64 | single-agent | Yes | 4 | 14,115 | 9 | $0.5439400 |
| 64 | four-agent | No | 64 | 4,523 | 6 | $0.3390675 |

Total: 254 returned responses, 1,026,047 tokens and $2.919815
estimated API cost. All responses reported `gpt-4o-2024-08-06`; usage journals
matched final accounting, with no uncertain reservations or budget stops.
Rates were $2.50/million input and $10/million output tokens. These are configured
estimates, not invoice charges or Codex allowance. Failed outcomes remain counted.

## What changed and what remains limited

Strict Designer replies now return a `choice` index and hypothesis. The adapter
maps that index to the current source-distinct untested architecture table.
The table and allowed index range are rebuilt for each request. Parameters are
controller-owned; the reply cannot override them. JSON-object mode retains the
parameter interface and controller duplicate checks.

An independent read-only replay reconstructed every request table from the frozen
architecture space and prior measured sources. All 55 returned indices mapped
to the recorded parameters and candidate hashes, and none identified an already
evaluated source. The portable report records the replay and script hashes.

This prevents selecting a previously evaluated table row; it does not guarantee
feasibility. The N=64 four-agent run chose four configurations that exceeded the
18,092-cell cap and two five-cycle configurations that missed the four-cycle
ceiling. It stopped for stagnation and retained the 64-cycle baseline, which
passed arithmetic simulation but is not a valid constrained selection.

The preceding action-schema and cycle-guidance studies remain unchanged. This
study uses a new seed and implementation with one run per method and length.
It cannot establish statistical superiority, a change in success probability
or lower whole-run cost. The zero-duplicate observation supports live compatibility;
the software tests separately enforce current-table mapping and continuation behavior.

## Protocol and evidence

Source commit: `da3ba3740e7bdeccb7929b4a1648592b5c53153d`.
Implementation digest: `edd579abcfa5a4b8264070641cb39f08f491d214aab7f297131cfcf45a70d5c8`.
The plan was recorded before paid requests: minimum cells, a four-cycle ceiling,
4× baseline cell cap, N=16/32/64, seed 51000, one repetition per mode, ten maximum
attempts, six minimum distinct evaluations and six-evaluation stall patience.
Each run had 250,000 tokens, a $1.50 estimate cap and 300 seconds; the total cap
envelope was $9. Method order was fixed within this single repetition.

Selections were frozen before independent held-out evaluation. Audits checked
source/template and saved measurement correspondence, selection replay, per-request
token/cost arithmetic, journals, response uniqueness, outcome digests and test settings.

[Portable per-run records](2026-12-01-indexed-design-validation.json) contain all
six outcomes, architectures, settings and evidence hashes. The dashboard lists
the report under **Compare methods → Published summaries**. Raw local evidence,
frozen source and audit scripts are under `build/indexed-design-validation/`.

## Reproduce

With the recorded source/runtime and an API key configured in the environment:

```sh
uv run accelerator-design compare --team indexed-design-validation \
  --methods single-agent four-agent --lengths 16 32 64 --repetitions 1 \
  --candidates 10 --min-candidates 6 --patience 6 \
  --goal min-area --target-latency 4 --seed 51000 \
  --live --provider openai --model gpt-4o --tokens 250000 \
  --dollars-per-run 1.5 --total-dollar-limit 9 \
  --input-usd-per-million 2.5 --output-usd-per-million 10 --wall-seconds 300
```

This makes paid requests and draws a fresh held-out seed after selection. Sampling
and provider behavior can change the results. Generic cells, cycles and logic
depth remain proxies, not physical chip-area or timing measurements.
