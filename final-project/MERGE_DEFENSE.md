# Merge-defense preparation

Use your own commits and the final source as evidence. Do not describe another
team member's work as your individual contribution.

## Why does trusted code generate the RTL?

The agent returns a validated architecture choice. `AgentMethod.proposal` maps
that choice to a current row of the trusted search space. `Controller` renders
and hashes the source, and `Evaluator` performs simulation and synthesis. This
bounds the problem and keeps the model from editing the reference answers,
acceptance rules, or measurement parser. The tradeoff is limited design freedom:
this project evaluates search within templates, not arbitrary RTL generation.

If an agent could supply trusted measurements or modify the harness, it could
make an invalid design appear successful. If architecture indices were not
validated against the current request, a stale reply could select a different
architecture from the one the model intended.

## What is the single-agent baseline?

The single-agent arm uses one shared conversation history for the same sequential
roles. The four-agent arm has separate bounded histories. Both use the same model,
RTL search space, tools, limits and success criteria within each model comparison.
This tests context organization. It does not compare four parallel computers with
one, and the role names do not imply independent concurrent hardware execution.

## What counts as pass@1 and pass@5?

An attempt is a complete search run. A success must return a design satisfying
the task's cell and latency limits and passing held-out correctness. Five
independent runs are kept for each task. If two succeed, pass@1 is 2/5 and pass@5
is 1; if all fail, both are zero. The report averages task-level metrics. A high
pass@5 with only five samples has coarse resolution and does not establish
optimal search quality.

## What does the ablation isolate?

The supplemental-case ablation keeps the Tester call, validation and diagnosis,
but omits its proposed vectors from development simulation. The mandatory suite
and held-out suite are unchanged. This tests the contribution of those additional
vectors. It is not a no-Tester experiment and does not remove the cost of the
Tester call.

## What prevents cherry-picking or repeated held-out tuning?

The plan declares every model, method, task and repetition. Failed attempts and
runs retain their budgets and denominators. Every selection is frozen before the
common held-out seed is drawn. Exclusive claims block continuation after freeze
and block another held-out evaluation after an interruption. Saved digests detect
changes; the archive verifier also checks the selected source, measured artifacts,
netlist counts, simulator markers, and usage journal. Hashes do not authenticate
an author who controls both the original data and its hashes.

## What would you improve next?

Use the actual final comparison and ablation results when answering. More tasks,
more repetitions and a wider design space would strengthen evidence. Physical
synthesis or timing analysis would be required for physical speed, area or energy
claims. More agents are a hypothesis to evaluate, not an improvement by definition.

## Give one concrete example of using evaluation to improve the system

The initial supplemental-case ablation unexpectedly ran longer and cost more.
Inspection showed that its new method name bypassed several controller checks;
this was a confound, not an observed benefit of additional testing. The study was
stopped before held-out evaluation. A shared agent-method registry and regression
tests fixed stopping, duplicate handling and continuation checks. The corrected
study reran all arms under the same limits. See the development audit for the
preserved outcomes and spending rather than claiming the initial comparison was
valid.
