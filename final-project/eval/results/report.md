# Final multi-model evaluation

All 90 predeclared corrected-study runs have complete held-out outcomes. 88 satisfy the declared success criterion. The canceled development study is excluded.

The tasks are exact signed dot products at N=16, 32 and 64, with latency at most N/2 and cells at most four times the baseline. Each row uses five fresh-context runs. See the [protocol](../protocol.md) for task definitions, budgets, stopping and held-out separation.

## Model identity

- Requested `gpt-4.1`; provider returned `gpt-4.1-2025-04-14`.
- Requested `gpt-4o`; provider returned `gpt-4o-2024-08-06`.

## Pass@k by task

| Model | Method | N | Successes | pass@1 | pass@5 | Median cycles | Median cells | Total API estimate |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| gpt-4.1 | four-agent | 16 | 5/5 | 100.0% | 100.0% | 2 | 6,480 | $0.299434 |
| gpt-4.1 | four-agent | 32 | 5/5 | 100.0% | 100.0% | 5 | 7,268 | $0.318582 |
| gpt-4.1 | four-agent | 64 | 5/5 | 100.0% | 100.0% | 4 | 14,115 | $0.446202 |
| gpt-4.1 | single-agent | 16 | 5/5 | 100.0% | 100.0% | 3 | 6,509 | $0.335792 |
| gpt-4.1 | single-agent | 32 | 4/5 | 80.0% | 100.0% | 5 | 7,268 | $0.455056 |
| gpt-4.1 | single-agent | 64 | 5/5 | 100.0% | 100.0% | 5 | 14,208 | $0.435050 |
| gpt-4o | four-agent | 16 | 5/5 | 100.0% | 100.0% | 3 | 6,509 | $0.319083 |
| gpt-4o | four-agent | 32 | 5/5 | 100.0% | 100.0% | 5 | 7,268 | $0.371803 |
| gpt-4o | four-agent | 64 | 5/5 | 100.0% | 100.0% | 5 | 14,208 | $0.392290 |
| gpt-4o | four-agent-no-supplemental | 16 | 5/5 | 100.0% | 100.0% | 3 | 6,509 | $0.316590 |
| gpt-4o | four-agent-no-supplemental | 32 | 5/5 | 100.0% | 100.0% | 5 | 7,268 | $0.354818 |
| gpt-4o | four-agent-no-supplemental | 64 | 5/5 | 100.0% | 100.0% | 5 | 14,208 | $0.394458 |
| gpt-4o | single-agent | 16 | 5/5 | 100.0% | 100.0% | 3 | 6,509 | $0.366660 |
| gpt-4o | single-agent | 32 | 5/5 | 100.0% | 100.0% | 5 | 7,268 | $0.443150 |
| gpt-4o | single-agent | 64 | 5/5 | 100.0% | 100.0% | 5 | 14,208 | $0.426432 |
| none | sweep | 16 | 5/5 | 100.0% | 100.0% | 2 | 5,710 | $0.000000 |
| none | sweep | 32 | 5/5 | 100.0% | 100.0% | 4 | 7,268 | $0.000000 |
| none | sweep | 64 | 4/5 | 80.0% | 100.0% | 6.5 | 10,871.5 | $0.000000 |

## Equal-weight task averages

| Model | Method | Tasks | Mean pass@1 | Mean pass@5 |
|---|---|---:|---:|---:|
| gpt-4.1 | four-agent | 3 | 100.0% | 100.0% |
| gpt-4.1 | single-agent | 3 | 93.3% | 100.0% |
| gpt-4o | four-agent | 3 | 100.0% | 100.0% |
| gpt-4o | four-agent-no-supplemental | 3 | 100.0% | 100.0% |
| gpt-4o | single-agent | 3 | 100.0% | 100.0% |
| none | sweep | 3 | 93.3% | 100.0% |

With five attempts, pass@1 is the successful fraction and pass@5 is one if any attempt succeeds. Metrics are averaged over tasks, not over candidates or individual model calls. Cycle/cell medians include successful selections; costs include all scheduled runs.

## Cost and evidence

The final study accounted for 1,955,040 tokens and $5.675399 in configured-rate API estimates, plus $0.000288 for compatibility. Including the canceled development study, demo and live red-team probes, the total estimate is **$9.435994**, below the $30 authorization.

See [machine-readable metrics](metrics.json), [frozen plan](plan.json), [full accounting](accounting.json), and [portable evidence](evidence.zip). The archive retains source snapshots, run records, model transcripts, testbenches, sources, logs, netlists and usage journals. Its verifier reconstructs the metrics from the original records without model calls.

```sh
uv run python -m accelerator_design.final_project verify final-project/eval/results/evidence.zip
```

## Interpretation and limits

Three related dot-product tasks; five samples per task. pass@5 is saturated by any success. No physical timing, area, or general agent superiority claim.

The sweep is a strong no-API-cost baseline. A difference between sample medians is descriptive, not a statistical claim of superiority. These tasks measure feasibility and correctness within trusted templates; passing does not mean the selected design is globally optimal. Generic cell count and cycle latency are not silicon area or elapsed physical time.

The [development audit](../development-study.md) documents how evaluation exposed an ablation-policy defect, how it was corrected and why those initial runs are not pooled into the final results. Earlier architecture iterations remain separately documented in the project experiment reports.


## Unsuccessful scheduled outcomes

| Run | Held-out arithmetic/protocol | Selected cycles | Cycle limit | Termination |
|---|---|---:|---:|---|
| `none-n64-r4-sweep` | pass | 64 | 32 | candidate_limit |
| `gpt-4.1-n32-r4-single-agent` | pass | 32 | 16 | stagnation |

These outcomes remain in the denominators and costs. Passing arithmetic alone does not satisfy the task constraint. See [machine-readable failure records](failures.json).
