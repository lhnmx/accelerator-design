# Accelerator design implementation

This branch adds a runnable evaluation/controller pipeline and three search
methods. Local hardware simulation, synthesis and a complete template sweep have
been validated as recorded below. Live model experiments remain unvalidated.
Offline tests and sweep results do not establish multi-agent superiority.

## Scope and decisions

- **Template-based search:** agents choose 1/2/4/8/16/32/64 multiply-accumulate
  lanes, up to the vector length. The controller generates RTL using one trusted
  template. All methods receive exactly the same design options. Arbitrary
  model-generated RTL and shell execution are not enabled.
- **Icarus retained:** simulation uses Icarus rather than the original proposal's
  Verilator. Gate counts use a fixed Yosys synthesis/ABC flow. This is an explicit
  implementation change to the proposed simulator choice.
- **Common baseline:** the one-lane version of the trusted template is the search
  baseline. The original visual-demo RTL remains unchanged and has its own
  integration check. Do not compare resource counts from different baselines.
- **Result contract:** result is valid on done and stable while idle until the
  next accepted start/reset. The provided template additionally preserves it
  during computation. The evaluator does not require this stronger behavior.
- **Bounded roles:** four-agent mode has four separate bounded message histories.
  Single-agent mode shares one history across the same tasks. This controls task
  structure while testing context separation; it is not an unconstrained
  autonomous single-agent baseline.
- **No hidden retries:** model transport retries and tool retries are disabled.
  Malformed candidate proposals consume attempts. Invalid orchestrator actions
  stop after three failures. Every model request receives a reservation.

These are the planned template fallback and implementation choices, not evidence
that any real comparison has already run.

## Setup

Use the repository's Python 3.14 / uv environment for normal development:

```sh
brew install icarus-verilog yosys uv
uv sync
```

The offline pipeline itself uses only the Python standard library and was also
checked with Python 3.11. Live runs lazily import the existing OpenAI dependency.
Configuration reads environment variables; .env files are no longer loaded
implicitly. Do not commit credentials.

Run from this checkout. The commands below write ignored files under
`build/merge-minds/`. No model API calls occur in these commands:

```sh
uv run python scripts/check.py --team merge-minds
uv run python scripts/check.py --team merge-minds --require-hardware

uv run accelerator-design evaluate --team merge-minds --length 16 --rtl rtl/dot_product.sv
uv run accelerator-design run --team merge-minds --method scripted --length 16 --candidates 2
uv run accelerator-design run --team merge-minds --method sweep --length 16 --candidates 4
uv run accelerator-design compare --team merge-minds --methods sweep --lengths 16 --repetitions 1 --candidates 4
```

For hardware validation across the complete template space (18 length/lane
combinations), run the required-hardware check above followed by:

```sh
uv run accelerator-design compare --team merge-minds --methods sweep --lengths 16 32 64 --repetitions 1 --candidates 6
```

The one-lane baseline plus the non-baseline attempts cover every legal lane
count at each length. The summary reports the selected feasible design; each
run's `run.json` retains individual candidate measurements, including over-cap
designs. Hardware checks and sweeps make no model API calls. Missing tools cause
nonzero exit codes and null performance measurements, not a successful benchmark.

Without uv, the standard-library path is:

```sh
python3 scripts/check.py --team merge-minds
PYTHONPATH=src python3 -m accelerator_design run --team merge-minds --method sweep
```

The scripted method is a deterministic plumbing demo, not an LLM result. The
`evaluate --rtl` command accepts trusted human-owned local RTL only; its lexical
checks are not a security sandbox for arbitrary hostile hardware source.

## Implementation map

| Module | Responsibility |
| --- | --- |
| `baselines/templates.py` | Trusted lane configurations and RTL generation |
| `tools/reference.py` | Exact Python answers, input validation, protected testbench |
| `tools/process.py` | Credential-free children, process-group timeout, CPU/log limits |
| `tools/evaluator.py` | Source policy, simulation, fixed Yosys synthesis, gate counts |
| `core/records.py` | Canonical hashes, candidate snapshots, atomic records |
| `core/controller.py` | Attempt accounting, repair parents, feasibility, selection |
| `core/llm.py` | Per-call token/cost reservations and provider usage reconciliation |
| `agents/methods.py` | Four contexts, shared single context, sweep, scripted demo |
| `experiments.py` | Selection freeze, held-out execution, full-denominator summaries |
| `cli.py` | Team-scoped commands and explicit live-run configuration |

## Evaluation and selection

Tool limits are recorded in evaluation settings and included in the evidence
hash. Compilation, simulation and version queries default to 60 seconds each;
synthesis has a separate 300-second allowance (`--synthesis-timeout`). Each run
defaults to a 3600-second wall budget (`--wall-seconds`), which still bounds all
commands and inference. Hardware validation and comparison sweeps should run
sequentially to avoid contention affecting timeouts.

The default `--synthesis-flow bounded` uses `synth -noabc`, followed by the
explicit ABC script `strash; dretime; map`, cleanup and structural checks.
This replaces the installed Yosys default ABC script, whose `&fraig -x` SAT
sweeping stage timed out on the 16-lane template even with a 300-second budget.
The script still maps to generic gates; it does not establish optimal area or
physical timing. `--synthesis-flow standard` retains the original `synth` flow
for reproduction. All methods in a comparison must use the same flow and limits.
The chosen flow and script hash are recorded. Regenerate all baselines and caps
when changing flows; gate counts from different flows must not be mixed.

The parent process drains and caps each tool log at 16 MiB (`--max-log-mib`).
On POSIX, generated files have a separate 128 MiB per-file limit
(`--max-artifact-mib`); this allows large Yosys JSON netlists without permitting
unbounded logs. These are per-file bounds, not an aggregate disk quota.
`log_limit` and `artifact_limit` are explicit infrastructure failures, never
RTL repair requests. Changing these limits invalidates cached evaluation
evidence. Old comparison directories are retained; reruns create new directories.

Each candidate must pass signed arithmetic and handshake tests. The harness
detects completion rather than assuming N cycles. It checks positive fixed
latency, changing external inputs, starts while busy (including the completion
edge), reset priority/cancellation, one-cycle done, idle stability, and acceptance
of a second transaction at L+1.

Tester-generated cases contain input vectors only. The trusted Python reference
supplies the answers. The initial implementation does not let the tester create
new protocol actions; protocol scenarios belong to the fixed harness.

Only passing candidates advance to synthesis. The fixed synthesis flow flattens
the design and runs Yosys checks. The parser rejects unknown modules, black boxes,
latches and unsupported/unmapped cell types. It reports generic gate-level
cells, including storage/control, plus a cell-type breakdown. Compilation
warnings fail the gate. This is not formal equivalence or comprehensive static
lint for arbitrary SystemVerilog.

The cap is `ceil(alpha * baseline_cells)`. The default alpha=4 is provisional,
not pilot-derived. The controller minimizes cycle latency under that cap and
keeps the incumbent on ties. Invalid/malformed/duplicate proposals consume
candidate attempts; exact passing duplicates can reuse cached measurements.
Repairs name a recorded source marked `repairable`: either a failed evaluation
or a correctly measured design that exceeds the resource cap. A passing,
feasible design is not a repair parent; exploration starts from the incumbent.
Baseline validation is outside the candidate count, but its time and tool calls
are included in run accounting.

After a repairable evaluation, the Tester receives the candidate source,
supplemental inputs, actual evaluation diagnostics and resource cap. For an
over-cap design, feedback also records the excess cell count. Its post-evaluation
diagnosis and repair recommendation are saved before the next Orchestrator
decision and passed directly to the Designer when a repair is selected. These
are advisory text; they cannot change measurements, tests or selection rules.
The diagnosis uses the same Tester context, completion cap, shared token/cost
budget and wall-time guard as test generation. The single-agent arm uses the
same calls with its shared context. Sweeps record deterministic feedback and
retain their frozen order without inference.

Failure evidence is checkpointed before diagnosis. Malformed diagnosis output
is recorded without an implicit retry; the Orchestrator can still use the
measured failure to repair. Budget exhaustion during diagnosis preserves the
failure and incumbent and stops the run. Tool infrastructure/global budget
failures stop immediately without spending model tokens on diagnosis.

Terminal run statuses distinguish normal `completed` runs, `budget_stopped`
runs with a verified incumbent, `setup_failed` baseline validation,
`infrastructure_failed` tool/evidence failures, and `run_failed` agent failures
(including exhaustion of the invalid-action allowance). `interrupted` records
a keyboard interrupt. The CLI returns nonzero for failure statuses; normal
completion and a bounded budget stop return zero. Inspect both `status` and
`termination_reason` when interpreting a run.

Source, suite, supplemental cases, tool versions and evaluation configuration
are hashed. Changed source or settings invalidate evidence. Tool absence,
compile failure, timeout, incorrect behavior and invalid synthesis produce
explicit failure records rather than zero-valued measurements.

## Live model runs: explicit configuration required

Confirm the provider, model, prices and per-run/total spending limits with the
team before running live experiments. This implementation supports OpenAI chat
completions with text messages and `max_completion_tokens`. Select a model that
supports that interface and temperature; unsupported responses fail visibly.
No model has been selected or tested on this branch.

Live commands require `--live --provider openai --model MODEL`, plus:

- `--dollars-per-run AMOUNT`
- `--input-usd-per-million RATE --output-usd-per-million RATE`
- `--tokens COUNT --completion-tokens COUNT`
- `--total-dollar-limit AMOUNT` for a comparison containing agent methods

The API key must be supplied through `OPENAI_API_KEY`. Do not put it in arguments.
The comparison refuses to start if the sum of scheduled per-run dollar caps
exceeds its explicit total limit.

Token reservations use a conservative UTF-8 byte allowance plus message framing
and a bounded completion allowance. They are estimates, not a provider-certified
token bound for every model. An unexpected usage overrun stops further calls but
preserves the completed response. Missing usage and failed calls retain the full
reservation and stop further inference. Exact budget exhaustion preserves the
last response. Estimates do not represent provider-reported monetary charges.

Each run has a fresh budget and fresh contexts. SDK retries are disabled, and all
roles charge the shared run budget. The provider request timeout is bounded by
the run's remaining wall time. Tool processes receive a restricted environment
without API keys. This is not an OS network sandbox; agents have no tools capable
of submitting executable source, filesystem paths or shell commands.

## Comparison protocol

The default matrix is three lengths, five repetitions and three methods (45
scheduled runs). Methods are interleaved within each repetition. All sweep
repetitions are retained explicitly, including repeated exhaustive sweeps, so
matched development seeds remain easy to inspect. A sweep receives no model
tokens or inference cost.

A comparison records its settings before execution. All selected sources and run
records are frozen before any held-out evaluation begins. By default, a new
held-out random seed is created only after this freeze; an explicit reproduction
seed is allowed but must differ from every development seed. Held-out results
never return to an optimization agent. Failures permit no repair or replacement.
Incomplete held-out execution blocks automatic reruns.

The summary reports all scheduled runs, held-out validity counts, termination
statuses, medians/min/max of valid latency/resources/improvement, and usage/cost/
runtime over all runs. Inspect the per-attempt records for failures and progress.
Tool/baseline/cap drift or mismatched agent inference settings invalidates the
comparison. A held-out tool-version change also invalidates that result.

Cycles and generic gate counts do not establish clock frequency, physical area,
energy or elapsed hardware speed. Template search is deliberately small; an
exhaustive sweep can identify the best configuration. Any agent advantage must
therefore concern limited-budget search efficiency/reliability, not novelty
beyond the template.

## Files and reproducibility

Each run directory contains `run.json` and read-only candidate snapshots.
The adjacent tools directory contains compiler/simulator/synthesis logs,
testbenches, netlists and individual `result.json` records. Comparisons also save
`plan.json`, `selection_manifest.json`, `heldout.json`, and `summary.json`.
Do not commit generated cases, logs, netlists or raw model conversations.

The binaries are recorded by version, not installed or globally pinned by this
project. Freeze a real environment and pilot configuration before collecting
comparison evidence. Porting to another Yosys version can introduce new mapped
cell types; review the allowlist rather than silently accepting unknown types.

## Local validation (2026-11-14)

Python 3.14.10, Icarus 13.0 and Yosys 0.71+post were used. The required-hardware
check passed 4 unit tests, 61 offline tests and all 5 integration test methods,
including all 18 legal length/lane combinations. The four configurations that
previously failed passed with the bounded mapping flow and larger artifact cap.
The largest netlist in the fresh sweep was 24,779,977 bytes, above the old 16 MiB
limit and below the new 128 MiB limit.

The fresh sweep used the documented defaults, alpha=4, seed=2026, 100 random
development cases, one repetition, and six candidate attempts per length.
All 18 configurations completed simulation and synthesis; all three selected
designs passed held-out validation. Over-cap designs were measured but excluded
from selection. No model calls were made.

| Vector length | Selected lanes | Latency (cycles) | Generic cells | Resource cap |
| --- | --- | --- | --- | --- |
| 16 | 8 | 2 | 6,480 | 8,880 |
| 32 | 8 | 4 | 7,228 | 11,984 |
| 64 | 16 | 4 | 14,115 | 18,092 |

Local evidence is in `build/merge-minds/validation.json`,
`build/merge-minds/bounded-recheck-b5fd246dbf64/summary.json`, and
`build/merge-minds/compare-3ddbf1d67b2a/`. These generated files are ignored by
Git. Earlier comparison directories remain available. Their standard-flow gate
counts must not be combined with this bounded-flow baseline. These are results
within the finite template space, not physical timing/area or an agent comparison.

## Remaining validation and delivery

1. Confirm model/provider/prices/spending and run a small live pilot.
2. Freeze the synthesis flow, alpha, budgets and experiment matrix; run the
   matched sweep/single-agent/four-agent comparison.
3. Create final figures/demo material from measured results and record human
   contributions. Neither a benchmark report nor final presentation is fabricated
   from the offline test doubles.

The original README's starter description and AGENTS.md's proposal-stage notes
are historical; this file describes the added implementation without rewriting
those existing documents.

## Persistent optimization sessions (2026-11-30)

The controller now owns stopping decisions. Agent `stop` replies are advisory:
by default agents must evaluate at least three distinct non-baseline designs,
then stop on an achieved explicit target, three distinct evaluations without
improvement, exhaustion of the shared source-deduplicated space, or the attempt
limit. Invalid/duplicate attempts still consume the attempt allowance. Safety,
time, tool and inference budget failures stop immediately. Deterministic sweeps
follow their frozen order until exhaustion or their attempt allowance.

The dashboard exposes minimum exploration, patience, maximum attempts, numeric
cycle/cell constraints, and explicit model/rate/session-budget settings. Prompt
text is guidance; only the numeric fields enforce constraints. The default GUI
method is Sweep (no API cost). The input/output rates are user-supplied accounting
estimates; changing the model does not automatically verify or update its prices.

Pause and Stop request a safe boundary after the current role call or hardware
evaluation. Pause can be continued. Stop is terminal. Continue on a completed
session adds the chosen number of attempts; Continue on a paused session keeps
its original attempt limit. Agent histories are bounded and checkpointed, and
candidate history, incumbent, cumulative token records, active wall time and tool
calls carry forward. New segments revalidate both the baseline and incumbent;
evaluator/tool/template drift prevents continuation. Evaluation caches are not
imported across segments. The parent record remains unchanged and an exclusive
continuation claim prevents spending the same saved budget through two branches.
Continue never replenishes a token/dollar/time budget. Exhausted or failed
sessions need a new explicitly configured session.

```sh
uv run accelerator-design run --team demo --method sweep --candidates 6
# Use the printed run.json path (only new schema-2 standalone runs support resume):
uv run accelerator-design run --team demo --resume build/demo/run-ID/run.json --candidates 6
```

For CLI pause/stop, atomically write `{"action":"pause"}` or `{"action":"stop"}`
to that active segment's `control.json`; the dashboard does this for you. A
process crash is not automatically resumed: only intact finalized paused or
completed segments can continue. Comparison runs and records associated with
held-out evaluation cannot be continued adaptively. Do not restart the dashboard
while a session is active; pause first.

Sweep now draws from the same architecture options as the agents (lanes,
topology, pipelining, storage and adder type), deduplicated by exact generated
source. A six-attempt sweep is partial, not exhaustive. Earlier 18-configuration
results describe the original lane-only space and must not be presented as
coverage of this expanded space. The original template function remains intact;
new representative hardware checks cover all 16 binary option combinations at
four lanes in addition to the original lane/length coverage.

The RTL tab reads the selected candidate snapshot and verifies its content hash.
Displayed benchmark facts come from the evaluator, not model-written claims.
`effective_delay` is a dimensionless cycles-times-logic-depth proxy, not physical
time or frequency. Goals requiring that proxy cannot select candidates missing
it. Session status and candidate correctness are separate: a passing incumbent
can remain available after a budget stop or failed exploration.

Validation for this update: 90 software tests passed (plus 29 subtests). The
required-hardware runner passed all six integration methods, including the 18
original lane/length combinations and the 16 extended option combinations.
Evidence is in `build/session-upgrade/validation.json` and the later software
regression report `build/session-upgrade/software-tests.xml` (the latter includes
one additional constraint-stopping regression).

A local GUI/API smoke test completed six Sweep attempts, continued to a linked
segment, paused, continued again, and stopped after the seventh cumulative
attempt. The session retained the incumbent, candidate history, cumulative tool
calls and active elapsed time, and exposed the selected Verilog snapshot. These
checks made no model requests. Live-model behavior with the new policy still
needs a paid pilot; mocked transport tests verify the controller's enforcement.
