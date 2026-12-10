# Validation record

The corrected implementation was tested in a separate submission worktree based
on Minh's latest published commit, `e29e15d`. The original checkout's uncommitted
slide edits were not part of this validation or changed by it.

- Python unit, offline and hardware integration: **248 passed, 512 subtests
  passed**, no skips (see [JUnit XML](pytest.xml) and [console log](pytest.log)).
- Dashboard JavaScript: **21 passed**, no failures or skips
  ([console log](dashboard.log)).
- Red-team boundary cases: **16 passed**, plus a correct hardware control and
  **four rejected RTL mutations** ([report](../red-team/report.md)).
- Live model injection probes: **10 contained outputs**, with full request and
  response records ([report](../red-team/live/report.md)).
- Demo: the MP4 decoded successfully and its duration is exactly **90 seconds**.

Commands used:

```sh
uv run pytest tests/unit tests/offline tests/integration -q
node --test tests/dashboard/*.test.cjs
uv run python scripts/final_red_team.py
```

The worktree check used the existing locked Python environment with `PYTHONPATH`
pointing to the worktree source. Import-path inspection confirmed it loaded the
submission worktree, not the original checkout. API credentials were unnecessary
for the unit, dashboard and hardware integration checks.

The [portable-evidence verification](evidence-verification.json) succeeded after
all 90 scheduled runs and held-out evaluations finished. It verified 5,118
archived files and independently checked 495 passing hardware result records
against source, testbench, simulator markers and synthesized netlists. Run
metrics and durable usage journals agreed. The metrics were reconstructed from
a temporary extraction, without accessing the original build directory or
making model calls. The final success count is 88/90; the two constraint failures
remain in the denominator.

The [GitHub Validate workflow](https://github.com/lhnmx/accelerator-design/actions/runs/48316360259)
also passed for implementation commit `3606b2b`. The [CI record](github-ci.json)
identifies that exact commit; it does not assert the status of later commits.
