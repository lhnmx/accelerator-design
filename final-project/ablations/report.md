# Supplemental-case ablation

This compares the full GPT-4o four-agent arm with the same system omitting Tester-generated supplemental vectors from development simulation. The Tester request, local validation, diagnosis, mandatory tests, stopping rules, deduplication and held-out suite remain. Each arm has five independent runs per task under the same limits.

| N | Full successes | Ablated successes | Full median cycles | Ablated median cycles | Full API estimate | Ablated API estimate |
|---:|---:|---:|---:|---:|---:|---:|
| 16 | 5/5 | 5/5 | 3 | 3 | $0.319083 | $0.316590 |
| 32 | 5/5 | 5/5 | 5 | 5 | $0.371803 | $0.354818 |
| 64 | 5/5 | 5/5 | 5 | 5 | $0.392290 | $0.394458 |

The full arm is reused from the main comparison, not counted as a second independent experiment. Matched development seeds control the reference cases; model sampling is still stochastic. Three related tasks and five runs per arm do not establish a general causal advantage. Trusted templates plus a strong fixed suite may leave little opportunity for extra vectors to change correctness.

Ablation outcomes belong to the corrected study only. The [development audit](../eval/development-study.md) preserves the confounded initial study and the controller-policy correction. See [final metrics and evidence](../eval/results/report.md) for pass@1/pass@5, per-task results and complete logs.


## Context organization: shared versus separate histories

The single-agent baseline is also a context-organization comparison: the same sequential roles share one history instead of separate bounded histories. It uses the same model, trusted search space, evaluator, stopping rules and aggregate budgets. This is distinct from the supplemental-case ablation above.

| Model | N | Separate-context successes | Shared-context successes | Separate median cycles | Shared median cycles |
|---|---:|---:|---:|---:|---:|
| gpt-4o | 16 | 5/5 | 5/5 | 3 | 3 |
| gpt-4o | 32 | 5/5 | 5/5 | 5 | 5 |
| gpt-4o | 64 | 5/5 | 5/5 | 5 | 5 |
| gpt-4.1 | 16 | 5/5 | 5/5 | 2 | 3 |
| gpt-4.1 | 32 | 5/5 | 4/5 | 5 | 5 |
| gpt-4.1 | 64 | 5/5 | 5/5 | 4 | 5 |

These are the same runs as the main baseline comparison; they are not additional independent samples. The measured differences are descriptive and do not establish that one context architecture is universally better.
