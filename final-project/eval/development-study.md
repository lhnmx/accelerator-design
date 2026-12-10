# Development evaluation and correction

The first December 9 study was stopped after 42 of 90 scheduled runs, before
any held-out inputs were generated or evaluated. It is preserved as development
evidence and is excluded from final pass@1/pass@5 and ablation results.

## What the evaluation exposed

The new `four-agent-no-supplemental` method name was accepted by configuration,
but three controller branches still recognized only `four-agent` and
`single-agent`. As a result, the ablation could use a different stopping policy,
honor an early stop that a full agent would have to override, and evaluate
repeated sources that the full agent would skip. A continuation time check also
missed the new method. This confounded an intended single-component ablation.

For example, the first GPT-4o N=16 full-agent run stopped after three attempts
with `target_achieved`, while the ablation used all six attempts. Their API
estimates were $0.063295 and $0.187710. Those differences cannot be attributed
solely to supplemental tests.

## Fix and verification

A shared `AGENT_METHODS` tuple now drives controller stopping, early-stop
rejection, duplicate handling and continuation-time checks. New regression tests
exercise target stopping and premature-stop rejection for the ablation; the
existing repeated-source test now includes all three agent methods. The complete
unit/offline suite passed after the correction: 240 tests and 278 subtests.

The coordinator was interrupted without interrupting its worker processes. The
already-started batch finalized before exit. All 42 started runs and their token
records were retained; 48 unstarted runs were canceled. There were no uncertain
usage reservations. No failed outcome was replaced with a success.

The corrected study starts all arms again with fresh contexts and a new frozen
source snapshot. It retains the original task definitions and five repetitions
per task, with a common lower $0.30 cap for all paid arms to preserve the overall
$30 authorization. Held-out inputs remain unavailable until all corrected
selections are frozen.

## Evidence and cost

[Status and accounting](results/development-study-status.json) record
$3.534557 for the development search, $0.000288 for its compatibility checks,
$0.063105 for the separate demo and $0.0321175 for the ten live red-team probes.
Together these are $3.6300675 in configured-rate estimates, not an invoice.
The new study reserves at most $22.70 including compatibility checks.

[Development evidence](results/development-evidence.zip) preserves the original
plan, source snapshot, all started runs, model transcripts, candidate sources,
measured tool artifacts and usage journals. It also includes the coordinator log
showing interruption. The archive's SHA-256 inventory detects changed files;
no held-out or final-comparison claim is made for this archive.

Earlier evaluations also motivated legal repair-parent feedback, cycle-feasible
lane guidance and indexed architecture choices. Their separate outcomes and
limitations are documented in [the historical experiment reports](../../docs/experiments/2026-12-01-indexed-design-validation.md).
