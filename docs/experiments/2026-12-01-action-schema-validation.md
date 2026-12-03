# Live action-schema validation — 2026-12-01

6 of 6 runs completed; 4 of 6 selected designs met the constraints and passed held-out simulation.
This is a compatibility check of legal-parent schemas and reduced Orchestrator context,
with one run per agent mode at N=16, 32 and 64. It is not an estimate of success rates
or a matched test of optimization quality or whole-run cost savings.

## Results

| N | Method | Valid selection | Selected cycles | Selected generic cells | Attempts | Duplicate proposals | Estimated API cost |
|---:|---|---:|---:|---:|---:|---:|---:|
| 16 | single-agent | Yes | 4 | 3,847 | 10 | 0 | $0.453307 |
| 16 | four-agent | Yes | 4 | 3,396 | 10 | 0 | $0.451535 |
| 32 | single-agent | No | 32 | 2,996 | 8 | 2 | $0.401175 |
| 32 | four-agent | Yes | 3 | 10,724 | 10 | 0 | $0.595847 |
| 64 | single-agent | Yes | 4 | 11,757 | 10 | 0 | $0.624783 |
| 64 | four-agent | No | 64 | 4,523 | 6 | 0 | $0.335045 |

All runs remain counted: 252 returned responses, 1,004,208 tokens and $2.8616925 estimated API cost.
The audit recorded 0 rejected actions, 0 invalid role outputs, 0 diagnosis errors and 2 duplicate proposals.
Every returned response reported `gpt-4o-2024-08-06`. Usage journals and final
records reconciled with no uncertain reservations. Costs use configured rates
of $2.50/million input and $10/million output tokens; they are not invoice charges
or Codex allowance.

## Observed limitation

The N=32 single-agent run stopped for stagnation without a feasible design.
It repeatedly proposed pipelined configurations that could not meet the four-cycle
ceiling and repeated two source-equivalent proposals. Its retained baseline passed
arithmetic simulation but took 32 cycles, so it is excluded from valid-selection metrics.
The N=64 four-agent run also stopped for stagnation: five proposals missed the
cycle ceiling and its three-cycle proposal exceeded the cell cap. It retained the
64-cycle baseline. Both infeasible selections remain in the denominator and all
costs remain counted.

Legal-parent schemas constrain available action names and parent hashes. The controller
still checks their pairing; the schema alone cannot establish repair correctness.
This study predates the additional explicit cycle-feasible lane guidance in context v4.

## Protocol and evidence

Frozen source commit: `dd2922450d96634748372d7c142ee6ae18c0cfc6`.
Implementation digest: `64bd72740963adfd07b3e73e5c97b8639e53363ecb683da0e2cb1471d53babcb`.
The plan was written before the first paid request: minimum cells under a four-cycle
ceiling and a 4× baseline cell cap; seed 49000; ten maximum attempts, six minimum
distinct evaluations, six-evaluation stall patience; 250,000 tokens, $1.50 and
300 seconds per run; $9 total cap envelope. Agent order was fixed within this
single repetition. This is not a method-ranking experiment.

Selected designs were frozen before independent held-out simulation. The audit
checked source/template and saved-measurement correspondence, best-feasible selection,
usage arithmetic, journals, response uniqueness, outcome digests and held-out settings.

[Portable per-run records](2026-12-01-action-schema-validation.json) include settings, architectures and evidence hashes.
The dashboard lists this report under **Compare methods → Published summaries**.
Raw local evidence, the frozen source and audit/export scripts are under
`build/action-schema-validation/`. Published summaries do not reverify absent raw artifacts.

## Reproduce

With the recorded source/runtime and an API key configured in the environment:

```sh
uv run accelerator-design compare --team action-schema-validation \
  --methods single-agent four-agent --lengths 16 32 64 --repetitions 1 \
  --candidates 10 --min-candidates 6 --patience 6 \
  --goal min-area --target-latency 4 --seed 49000 \
  --live --provider openai --model gpt-4o --tokens 250000 \
  --dollars-per-run 1.5 --total-dollar-limit 9 \
  --input-usd-per-million 2.5 --output-usd-per-million 10 --wall-seconds 300
```

This makes paid requests and draws a fresh held-out seed after selection. Model sampling
and provider behavior can change the results. No old study was rerun or rewritten.
