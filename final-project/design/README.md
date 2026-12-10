# Specification provenance

`spec.md` and `design.md` preserve the team's original proposed requirements and
architecture from course-repository commit `cf32373` (November 9, 2026). Their
proposal-status wording is intentional. Copies here make the final submission
self-contained; their addition here is not a claim that late edits change the
November 13 specification grade. Historical relative links inside the design
refer to the original course repository.

The implemented system uses Icarus Verilog instead of the proposed Verilator,
and agents select trusted parameterized RTL instead of editing arbitrary source.
All agent methods and the sweep share that template space. The controller also
supports additional objectives and a dashboard. See
[the implemented architecture](../../docs/architecture.md) and
[implementation details](../../IMPLEMENTATION.md).

The team should confirm with its TA whether these changes require the
changed-project specification process. No notification or TA approval is claimed.

[The provenance record](provenance.json) records the original commit, dates and
Git blob hashes and confirms that both copies are byte-for-byte identical. The
original repository is private; this record does not establish grader access.
The team should provide the already-submitted course specification history if
the TA needs to verify the November cutoff.
