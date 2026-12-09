# Final project submission — merge-minds

This repository implements a bounded multi-agent hardware-search system and
compares it against a single agent and a deterministic parameter sweep. The
agents choose trusted dot-product RTL architectures; trusted tools determine
correctness, feasibility and measurements.

| Requirement | Evidence |
|---|---|
| Two specification documents | [Spec](design/spec.md), [design](design/design.md), [provenance and changes](design/README.md) |
| Evaluation cases and protocol | [Frozen evaluation protocol](eval/protocol.md); machine-readable cases and plan accompany results |
| Models, pass@1/pass@5 and single-agent comparison | [90-run final report](eval/results/report.md), [metrics](eval/results/metrics.json), [failures retained](eval/results/failures.json) |
| Run records and logs | [Portable evidence](eval/results/evidence.zip), [verification record](validation/evidence-verification.json) |
| Architecture ablation | [Supplemental-case and context-organization comparisons](ablations/report.md) |
| At least 10 red-team cases | [16 boundary cases](red-team/report.md), [10 live injection probes](red-team/live/report.md) |
| Harness accuracy and potency | [Real RTL mutation controls](red-team/report.md#harness-potency), held-out integrity tests |
| Approximately 90-second demo | [90-second MP4](demo/demo.mp4), [recording and evidence](demo/README.md) |
| Personal self-assessment | [Draft](self-assessment.md), pending author revision to meet the handwritten requirement |

The corrected study completed all 90 scheduled runs; 88 met the full success
criterion. Both four-agent model arms achieved 100% task-average pass@1 and
pass@5 on this small three-task set. Two baseline failures remain counted.
Total estimated API spending, including canceled development, demo and red-team
work, was $9.305754. These results do not establish general agent superiority.

See the [development audit](eval/development-study.md) for the ablation-policy
defect found and corrected before held-out evaluation, and the
[validation record](validation/README.md) for tests and evidence verification.

See the [project README](../README.md) for setup and the working dashboard.
Run `uv run pytest tests/unit tests/offline tests/integration` and
`node --test tests/dashboard/*.test.cjs` for validation. Real hardware tests
require Icarus and Yosys; skipped tests do not count as a hardware pass.

Run `uv run python scripts/check_submission.py` for the technical deliverable
check. It makes no model requests and does not assert completion of the manual
course requirements.

Submit the immutable GitHub commit URL by December 10, 2026, 11:59 PM ET. The
repository does not establish CourseWorks submission or merge-defense booking.
Each student must complete the defense before December 13 with the TA.
