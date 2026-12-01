# Live recovery-update validation — 2026-12-01

All six runs of the updated agent controller completed, selected feasible designs,
and passed independent held-out simulation. No rejected actions, malformed role
outputs, repeated-source proposals, diagnosis errors, or budget stops occurred.
This verifies live compatibility of the update; because no action was rejected,
these runs do not themselves exercise recovery after a rejection. Deterministic
offline tests cover that path in both agent modes.

The update provides the exact exploration parent and eligible repair parents,
then includes validation feedback and retries remaining after a rejected action.
It retains the three-consecutive-rejection limit. The earlier failed run in the
[27-run comparison](2026-12-01-goal-coverage.md) remains unchanged and counted.

## Results

Each agent mode had three scheduled repetitions. All selected designs took four
cycles. Cell counts and cost estimates are median [minimum, maximum].

| Method | Valid held-out selections | Generic cells | Estimated API cost per run |
|---|---:|---:|---:|
| Single-agent | 3/3 | 3,847 [3,847, 3,847] | $0.27255 [$0.25722, $0.31110] |
| Four-agent | 3/3 | 3,812 [3,812, 3,812] | $0.30680 [$0.302485, $0.3520225] |

The six runs used 639,496 tokens across 199 returned responses, with $1.8021775
total configured-rate API cost. Every response reported `gpt-4o-2024-08-06`.
Usage journals reconciled with final records, and no uncertain reservations
remained. These estimates use $2.50/million input and $10/million output tokens;
they are neither invoice charges nor Codex allowance.

## Protocol

The frozen implementation was commit
`c412b1d89676e6fd31dac850772b853f41bdc926`, with digest
`ede64a0a0aa817135b97bc8559d32a462b0a310eaa4e9e137aaeec64cb448eb7`.
The plan was recorded before the first paid request. It used N=16, minimum cells
under a four-cycle ceiling, development seeds 48000–48002, up to ten attempts,
six minimum distinct evaluations and six evaluations of stall patience.
Method order rotated between repetitions. Each run had 250,000 tokens, a $1.50
estimate cap and 300 seconds; the total authorized cap envelope was $9.

Selected designs were frozen before held-out evaluation. The audit verified
outcome digests, independent test settings, source/template correspondence,
saved measurement and harness hashes, best-feasible selection replay, per-request
token/cost arithmetic, usage journals and unique response identifiers.

This is a separate six-run validation with new seeds and no matched old-version
control. It does not establish improved success rates, statistical superiority,
or an optimization benefit from the feedback change. The broader original
comparison remains the relevant descriptive evidence about method performance.

## Reproduce and inspect

[The portable JSON](2026-12-01-recovery-validation.json) contains all six runs,
architectures, metrics, costs, settings and evidence hashes. The dashboard lists
it under **Compare methods → Published summaries**. Local raw evidence and the
frozen source snapshot are under `build/recovery-validation/`.

To repeat the design using the recorded commit and runtime, configure the API
key in the environment and run:

```sh
uv run accelerator-design compare --team recovery-validation \
  --methods single-agent four-agent --lengths 16 --repetitions 3 \
  --candidates 10 --min-candidates 6 --patience 6 \
  --goal min-area --target-latency 4 --seed 48000 \
  --live --provider openai --model gpt-4o --tokens 250000 \
  --dollars-per-run 1.5 --total-dollar-limit 9 \
  --input-usd-per-million 2.5 --output-usd-per-million 10 --wall-seconds 300
```

This performs paid requests and draws a fresh held-out seed after selection.
The original seed and runtime are recorded in the JSON. Sampling and provider
behavior can change the results.
