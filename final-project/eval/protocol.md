# Final evaluation protocol

The final evaluation is a separate, predeclared experiment. An initial December 9 study was stopped before held-out evaluation after an
ablation-policy defect was found; see [the development audit](development-study.md).
The corrected study uses a fresh frozen source snapshot. Historical December 1
results remain in `docs/experiments/` and are not pooled into this evaluation.
The machine-readable plan and source snapshot are frozen before model calls.

## Tasks and success

The three tasks compute exact signed 8-bit dot products at N=16, 32 and 64.
Each task minimizes cycle latency, requires latency <= N/2, and limits generic
cells to four times the measured sequential baseline. A successful attempt must
finish as `completed` or `budget_stopped`, retain a feasible selected design, and
pass the independent held-out arithmetic and protocol suite. An unchanged
sequential baseline cannot satisfy the cycle target. This is a feasibility and
correctness success metric, not a claim of finding the best design.

One attempt means one complete search run, not one model call or RTL candidate.
Each run has six charged candidate attempts, three minimum distinct evaluations,
three evaluations of stall patience, 150,000 tokens, a $0.30 estimated API cap,
and 300 seconds. Invalid proposals, duplicate sources, rejected actions and
failed runs consume their normal budgets and remain in the scheduled denominator.
Fresh contexts are used for every run. There are no implicit provider retries.

## Comparison and ablation

- GPT-4o and GPT-4.1: single-agent and four-agent, three tasks, five repetitions
  per task (60 paid runs).
- GPT-4o: four-agent with supplemental Tester cases disabled, on the same tasks
  and repetitions (15 paid runs). The same Tester call, validation and diagnosis
  remain; only its supplemental inputs are omitted from development evaluation.
  The original proposed cases remain in model decisions and transcripts.
- A no-model parameter sweep on each task and repetition (15 runs).

The full GPT-4o arm is shared between the main comparison and ablation. The
ablation changes a testing component, not the mandatory correctness harness.
All methods choose from the same trusted parameterized RTL space. Models do not
write arbitrary RTL, run shell commands, supply numeric measurements, or edit
acceptance rules.

Development seeds 62000–62004 are matched by repetition. Method/model order
rotates. Three independent runs may execute concurrently in separate processes;
wall-clock timing is therefore descriptive and is not a controlled speed
comparison. Candidate and token limits are identical between agent methods.

## Held-out separation and pass@k

Each development suite contains deterministic edge cases, 100 seeded random
arithmetic cases and protocol tests. Tester-proposed cases may supplement only
that suite. Every selection across both models, the ablation and sweep is frozen
before a fresh common held-out seed is generated. Held-out suites have no
model-supplied cases. The harness covers signed extremes, input capture, reset
cancellation/priority, busy-start rejection, completion timing and repeated
transactions. A reserved or partially executed held-out evaluation cannot be
silently rerun.

For a task with n attempts and c successes:

`pass@k = 1 - choose(n-c, k) / choose(n, k)`

The estimator is defined only for n >= k. With five attempts, pass@1 = c/5 and
pass@5 is 1 if any attempt succeeds, otherwise 0. Report each task separately,
then take an equal-weight mean over the three tasks. Do not interpret the fraction
of successful individual runs as pass@5. Five samples and three related tasks
provide limited statistical resolution; pass@5 can saturate easily.

## Cost and provenance

The user authorized $30 total. The corrected evaluation reserves 75 × $0.30
= $22.50; two compatibility checks reserve $0.10 each. The prior development
study, initial compatibility checks, demo and ten live red-team probes together
used $3.6300675 in configured-rate estimates, with no uncertain reservations.
The resulting combined ceiling is $26.3300675, below the authorization. Unused caps are not evidence of spending. Report actual returned
token usage and retained reservations; configured-rate estimates are not invoices.

Frozen standard rates per million input/output tokens are GPT-4o $2.50/$10 and
GPT-4.1 $2/$8, checked against the [GPT-4o model page](https://developers.openai.com/api/docs/models/gpt-4o)
and [GPT-4.1 model page](https://developers.openai.com/api/docs/models/gpt-4.1)
on December 9, 2026. Cached-input discounts are not assumed. Save the model
identifier returned by the provider; stop on identity drift rather than silently
pooling versions.

## Reproduction

```sh
uv run python -m accelerator_design.final_project prepare build/final-eval
# Paid: requires OPENAI_API_KEY or a local .env and the declared authorization.
uv run python -m accelerator_design.final_project run build/final-eval
# Read-only reporting and export:
uv run python -m accelerator_design.final_project report build/final-eval
uv run python -m accelerator_design.final_project export build/final-eval \
  --destination final-project/eval/results/evidence.zip
uv run python -m accelerator_design.final_project verify \
  final-project/eval/results/evidence.zip
```

Do not overwrite the supplied plan or evidence with a reproduction. Use a new
output directory and account for its additional API spending. The frozen source
snapshot in the evidence records the actual implementation used by the study.

## Threats to validity

The task family and template space are small. Models can know common dot-product
architectures. Held-out inputs prevent reusing particular development vectors,
but do not establish generalization to new hardware workloads. Shared hardware
limits, protected reference answers, schema validation, immutable candidate IDs,
selection freezing, complete denominators and evidence checks limit common
cheating paths. Content hashes detect corruption, not malicious authorship.
Cycle counts, generic cells and logic depth are proxies for design properties;
they do not measure silicon frequency, physical area or energy.
