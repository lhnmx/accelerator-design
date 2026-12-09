# Accelerator design implementation

This branch adds a runnable evaluation/controller pipeline and three search
methods. Local hardware simulation, synthesis and a complete template sweep have
been validated as recorded below. Live gpt-4o pilot runs and paid continuation
have also been exercised; these plumbing checks are not a claim of agent superiority.
Offline tests and sweep results do not establish multi-agent superiority.

## Scope and decisions

- **Template-based search:** agents choose 1/2/4/8/16/32/64 multiply-accumulate
  lanes, up to the vector length, plus topology, pipelining, storage mode and
  adder type. The controller generates RTL using trusted templates. All methods receive exactly the same design options. Arbitrary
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
  stop after three consecutive failures. Every model request receives a reservation.

These implementation choices are separate from the validation results recorded
below.

## Setup

Use the repository's Python 3.14 / uv environment for normal development:

```sh
brew install icarus-verilog yosys uv
uv sync
```

The offline evaluator/controller does not need an OpenAI client. Live runs
lazily import the OpenAI dependency. The test suite includes SDK transport tests
using simulated responses and the locked tokenizer dependency; install the project
dependencies even for these no-cost tests. Python 3.14 is the supported environment.
The CLI reads environment variables. The local dashboard also reads a repository
.env file when present, without overriding supplied environment variables. Do not
commit credentials; the live verification session supplied its key in memory.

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

For a small comparison smoke test, run the required-hardware check above followed by:

```sh
uv run accelerator-design compare --team merge-minds --methods sweep --lengths 16 32 64 --repetitions 1 --candidates 6
```

This six-attempt search covers only part of the expanded architecture space.
The integration suite simulates all 195 distinct architecture/length combinations
and synthesizes the original 18 lane/length combinations plus 16 option combinations. The summary reports the selected feasible design; each
run's `run.json` retains individual candidate measurements, including over-cap
designs. Hardware checks and sweeps make no model API calls. Missing tools cause
nonzero exit codes and null performance measurements, not a successful benchmark.

With a Python 3.14 environment and the project dependencies already installed,
the underlying commands can also be invoked directly:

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
or a correctly measured design that misses an enforced constraint. A passing,
feasible design is not a repair parent; exploration starts from the incumbent.
Baseline validation is outside the candidate count, but its time and tool calls
are included in run accounting.

The Orchestrator receives the exact exploration parent and the complete list of
eligible repair parents, including failures outside its recent-attempt window.
A rejected action returns its validation error and remaining rejection allowance
on the next decision. This feedback clears after a valid action; the existing
three-consecutive-rejection limit and authoritative parent validation still apply.
The baseline is never a repair parent, even when it misses a requested target.

After a repairable evaluation, the Tester receives the candidate architecture,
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
Live pilots use gpt-4o. --response-format auto selects strict role schemas for
known GPT-4o/4.1 base models and JSON-object mode for unknown model families.
Use --response-format json_object or json_schema to choose explicitly. The
controller still validates every response locally. A schema rejection does not
trigger an implicit retry or format fallback. Model availability is not inferred
from its name.

For controller action decisions, strict schemas enumerate the current incumbent,
recorded repairable parents, and null (for stop). Repair is excluded when no
repairable candidate exists. The schema is rebuilt for each decision; stale
history cannot add a parent. The controller still checks the action-parent
pairing and exploration requirements, including responses in JSON-object mode.
Strict Designer requests select an integer `choice` from the current table of
distinct untested RTL rows. The adapter maps that choice to trusted parameters;
models cannot supply overrides alongside the choice. Each request gets a fresh
index range and table, and the range is checked locally after the paid response.
An empty table makes no request. Evaluated sources are absent, while proposals
whose testing never completed remain available. JSON-object mode retains the
parameter interface and controller duplicate detection. Strict run metadata uses
`response_schema_policy: legal-actions-indexed-designs-v3`; JSON-object mode has
no response-schema policy.

Live commands require `--live --provider openai --model MODEL`, plus:

- `--dollars-per-run AMOUNT`
- `--input-usd-per-million RATE --output-usd-per-million RATE`
- `--tokens COUNT --completion-tokens COUNT`
- `--total-dollar-limit AMOUNT` for a comparison containing agent methods

The API key must be supplied through `OPENAI_API_KEY`. Do not put it in arguments.
The comparison refuses to start if the sum of scheduled per-run dollar caps
exceeds its explicit total limit.

For supported GPT-4 text-chat models, prompt reservations use tiktoken counts
plus message framing, 15% headroom and 128 tokens, then add the completion cap.
Strict schemas receive an additional serialized UTF-8-byte allowance plus 256
tokens for provider schema framing; provider usage reconciles the entire prompt.
Unknown model families or unavailable encodings retain the UTF-8 fallback.
The tokenizer may fetch its public encoding table on first use; this is not a
paid model request. Architecture descriptions and compact historical context
replace repeated RTL/tool metadata in prompts; complete evidence stays in artifacts. They are estimates, not a provider-certified
token bound for every model. An unexpected usage overrun stops further calls but
preserves the completed response. Missing usage and failed calls retain the full
reservation and stop further inference. Exact budget exhaustion preserves the
last response. Estimates do not represent provider-reported monetary charges.

Each new session has a fresh budget and contexts; continuation restores
cumulative usage and bounded role histories. SDK retries are disabled, and all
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
Tool/baseline/cap drift, mismatched goals/constraints/exploration policy or
architecture spaces, and mismatched agent inference settings invalidate the
comparison. Held-out validity applies the same numeric constraints as selection.
The objective and objective_improvement_percent fields follow the chosen goal;
the older improvement_percent field remains cycle reduction only. A held-out tool-version change also invalidates that result.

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
Routine build output stays ignored. The final-project submission is an explicit
exception: publish reviewed, credential-free cases, logs, netlists and model
transcripts in compressed evidence bundles under `final-project/eval/results/`.
Keep original records and their hashes intact; portable path mappings belong in
the bundle index, not in rewritten original records.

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

1. Live pilots and paid continuation are exercised. Choose the final experiment
   configuration and verify provider prices before collecting report evidence.
2. Freeze the synthesis flow, alpha, budgets and experiment matrix; run the
   matched sweep/single-agent/four-agent comparison.
3. Create final figures/demo material from measured results and record human
   contributions. Neither a benchmark report nor final presentation is fabricated
   from the offline test doubles.

The dated validation sections describe the code and search space at that time.
Use the current commands and the latest validation section for the expanded system.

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
session adds the chosen number of attempts; paused/budget-stopped sessions use
remaining attempts, or add attempts if their previous allowance is exhausted. Agent histories are bounded and checkpointed, and
candidate history, incumbent, cumulative token records, active wall time and tool
calls carry forward. Partially finished attempts remain counted; continuation
starts the next attempt. New segments revalidate both the baseline and incumbent;
evaluator/tool/template drift prevents continuation. Evaluation caches are not
imported across segments. The parent record remains unchanged and an exclusive
continuation claim prevents spending the same saved budget through two branches.
Continue never resets prior spending. Token/dollar total limits may be explicitly
increased with --resume-token-limit and --resume-dollar-limit (or the dashboard
checkbox); omitted limits stay unchanged. Wall/tool limits remain cumulative.
Uncertain/overrun accounting and failed sessions cannot be continued.

```sh
uv run accelerator-design run --team demo --method sweep --candidates 6
# Use the printed run.json path (only new schema-2 standalone runs support resume):
uv run accelerator-design run --team demo --resume build/demo/run-ID/run.json --candidates 6
# For a paid session stopped by its token limit, explicitly raise the TOTAL cap:
uv run accelerator-design run --team demo --resume build/demo/run-ID/run.json --resume-token-limit 150000
```

For CLI pause/stop, atomically write `{"action":"pause"}` or `{"action":"stop"}`
to that active segment's `control.json`; the dashboard does this for you. A
process crash is not automatically resumed: only intact finalized paused or
completed or budget-stopped segments can continue. Comparison runs and records associated with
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
checks made no model requests. Later live-model pilots and budget continuation checks are recorded below.

## Budget reliability and live validation (2026-11-30 local)

Token and dollar limits are independent. The previous $10 session stopped with
19,810 of 50,000 tokens accounted because its next byte-based reservation needed
34,103 tokens. Its dollar balance was not exhausted. Supported-model token
counting, compact architecture context, and explicit stop details now make this
visible. New CLI/dashboard sessions default to 100,000 tokens; existing sessions
keep their saved limits unless an increase is explicitly requested.

The original session was continued with a 150,000-token total limit and its
original $10 ceiling. It completed six cumulative attempts, selected a two-cycle
N=16 design (6,334 generic cells), and retained all five prior request records.
Its cumulative estimate was $0.1745525, including the original $0.057715. A
separate GUI continuation completed eight cumulative attempts while preserving
all 24 prior request records and the original parent digest.

Validation used Python 3.14.10, OpenAI SDK 3.50.0 and tiktoken 0.14.0. The software
suite passed 122 test methods plus 43 subtests, and the dashboard logic passed
10 Node tests. Seven hardware integration methods passed, including 232
subtests. The exhaustive sweep separately simulated and synthesized every one
of the 195 distinct architecture/length pairs, with passing measured results.
All three exhaustive selections passed held-out evaluation.

| Length | Distinct designs | Selected cycles | Selected generic cells |
| --- | ---: | ---: | ---: |
| 16 | 53 | 2 | 5,710 |
| 32 | 65 | 2 | 10,733 |
| 64 | 77 | 4 | 11,757 |

Two separate live comparison pilots each covered three methods, three lengths,
and two repetitions, with six allowed attempts per run, 150,000 tokens and a
$0.50 per-agent-run ceiling. The configured rates were $2.50/M input tokens and
$10/M output tokens; costs below are accounting estimates, not invoice totals.
The strict-schema requests reported model `gpt-4o-2024-08-06`.

| Output policy | Held-out valid selections | Invalid role outputs | Invalid orchestrator actions | Estimated API cost |
| --- | ---: | ---: | ---: | ---: |
| JSON object | 18/18 | 12 | 1 | $1.9607 |
| Strict role schemas | 18/18 | 0 | 0 | $2.0893 |

The JSON-object pilot exposed illegal lane choices and wrong vector lengths.
Strict schemas constrain those choices before local validation and hardware
evaluation. These small stochastic pilots demonstrate plumbing and reliability;
they do not establish that four agents outperform the single-agent or sweep
methods. Duplicate proposals still consume attempts, and a six-attempt search
is not exhaustive. The exhaustive table is limited to this trusted template
space and generic synthesis flow.

Local evidence (generated files remain ignored by Git):

- `build/hour-test/software-tests.xml` and `dashboard-tests.tap`
- `build/hour-comparison/compare-da3f46e1782b/summary.json`
- `build/strict-comparison/compare-e0cd7acdaa7c/summary.json`
- `build/exhaustive-validation/compare-d3a3d4705d8a/summary.json`
- `build/live-run/budget-fix-continued/run.json`

To reproduce the exhaustive hardware check without paid model calls:

```sh
uv run accelerator-design compare --team exhaustive-check --methods sweep \
  --lengths 16 32 64 --repetitions 1 --candidates 1000 \
  --tool-calls 2000 --wall-seconds 1800
```

For live comparisons, explicitly select `--live --provider openai --model gpt-4o
--response-format json_schema`, the desired matrix, and the required token,
per-run dollar, total-dollar and input/output rate flags. A new comparison
creates new frozen records; do not reuse held-out outcomes adaptively.

Additional strict-schema pilots completed the Min Area (with a four-cycle
ceiling), Min Delay and Balanced goals with feasible selections. A live GUI
Pause/Continue/Stop check retained the parent usage records and a verified
incumbent. Scoped history selection opened two otherwise identically named
comparison runs correctly, and the browser reported no console errors.

The verification session accounted for 807 unique paid request records and
1,791,495 provider-reported tokens, with no retained unknown-usage reservations.
Its estimated incremental API cost was $5.5925025 at the configured rates.
`build/hour-test/verification-summary.json` deduplicates cumulative continuation
records and excludes spending before the verification session began.

## Missing-measurement failure handling (2026-12-01)

Balanced scoring and Min Area latency checks previously attempted arithmetic on
missing measurements before classifying an evaluator failure. This could label
a tool-budget stop as malformed agent output, continue spending on another
attempt, or prevent diagnosis and repair of an actual simulation failure.

The controller now handles terminal tool failures and invalid passing evidence
before scoring. Only feasible measured results enter goal-specific comparisons.
Design failures still reach diagnosis and repair, and the verified incumbent is
preserved on infrastructure and budget stops.

Validation: 123 software test methods and 74 subtests passed. Regression cases
cover all four goals with five terminal failure types, invalid evidence, and
missing-measurement repair. Four real Icarus/Yosys runs each exhausted a six-call
tool budget after validating the baseline and stopped at the first candidate,
with the baseline retained. These checks made no paid model requests. Evidence:
`build/continued-validation/failure-handling-tests.xml` and
`build/continued-validation/hardware-failure-summary.json`.

## Hardware subprocess deadline accounting (2026-12-01)

The subprocess runner now distinguishes a command reaching its own timeout from
the session exhausting its remaining wall time. Session exhaustion reports
`wall_timeout`, which stops the controller without asking the model to diagnose
or repair a global budget failure. Absolute deadlines include process startup;
launching a child no longer grants additional time beyond either limit.

Validation: 125 software test methods and 76 subtests passed, including real
sleeping processes and delayed-startup checks for both deadlines. The delayed
startup checks verify that the runner does not wait again once setup has used
the available time. Evidence: `build/continued-validation/deadline-tests.xml`.
All seven hardware integration methods and 232 subtests also passed; evidence:
`build/continued-validation/deadline-hardware-tests.xml`.
Changing this runner changes the evaluator fingerprint, so historical records
remain readable but continuations require a fresh session under this evaluator.

## Continuation compatibility preflight (2026-12-01)

CLI and dashboard continuation now compare the saved evaluator fingerprint with
current code before claiming the parent or launching a child. This local check
uses saved settings and tool versions; it does not run hardware commands or
make model requests. Live tool versions and measurements are still revalidated
when a compatible continuation starts.

The dashboard uses the same finalized-record validator as the CLI, so altered
records, comparison records, previously continued segments, and incompatible
evaluator code show an explanation with Continue disabled. Historical results
and verified RTL remain available for inspection.

Validation: 128 software methods and 79 subtests, 10 dashboard tests, and all
seven hardware integration methods with 232 subtests passed. A real two-attempt
sweep continued to four cumulative attempts and 27 cumulative tool calls without
changing the parent. The original recovered paid run was rejected locally for
evaluator incompatibility without changing it. Browser checks confirmed the
disabled control and explanation for that run, and an enabled Continue control
for the fresh child. No additional paid model requests were made.

Evidence is under `build/continued-validation/`: `continuation-preflight-tests.xml`,
`continuation-hardware-tests.xml`, and `continuation-preflight-summary.json`.
The browser check used a temporary server on port 8081, then stopped it. Existing
dashboard processes load this server-side update when restarted.

## Distinct RTL exploration (2026-12-01)

An audit of the earlier strict-schema pilot found 10 repeated RTL proposals
among 35 single-agent attempts. Different template parameter combinations can
generate the same source, so comparing the parameter dictionaries alone misses
some repeats.

The Designer receives a compact table of remaining distinct RTL choices. The
Orchestrator receives the remaining count because it chooses an action and
parent, while the Designer chooses architecture parameters. Legal action parents,
rejection feedback, constraints and measured history remain available.
The controller detects repeats by generated source hash before requesting tester
vectors or running hardware tools. Previously evaluated designs, including the
baseline and unchanged failed designs, are skipped. Their orchestrator/designer
usage and attempt charge remain counted. Unevaluated proposals whose tester
output failed may still be retried. Continuations retain the evaluated set.
The search policy and context policy are versioned in saved run metadata.

For context policy `compact-designer-choices-v3`, paired local
measurements of reconstructed initial Orchestrator prompts (same instructions,
state, no history) reduced estimated tokens from 1,317 to 612 at N=16, 1,470 to
613 at N=32, and 1,622 to 613 at N=64. The Designer payload was identical before
and after. These are `o200k_base` tokenizer estimates excluding the unchanged
schema framing, not provider-reported or whole-run cost savings. The measurement
and script are under `build/prompt-context-validation/`; no paid request or
hardware evaluation was used. Earlier published experiments retain their frozen
context implementations.

The `compact-cycle-options-v4` policy additionally gives Orchestrator,
Designer and Tester the lane choices that can meet an explicit cycle ceiling,
separately for pipelined and unpipelined templates. For N=32 and a four-cycle
ceiling, the lists are `[8, 16, 32]` unpipelined and `[16, 32]` pipelined.
This is a calculation from `N / lanes + int(pipelined)`, explicitly labeled
as planning guidance. It does not predict cells, remove architectures from the
search space, skip hardware evaluation, or change acceptance criteria. It addresses
observed proposals that repeatedly chose five-cycle pipelined designs for a
four-cycle ceiling. The earlier v3 prompt-size measurements do not quantify v4.
The guidance was checked against all 195 existing exhaustive measurements at
cycle ceilings 1, 2 and 4 (585 comparisons, all agreeing). This read-only check
validates the arithmetic guidance against saved measurements; it is not a new
hardware run or evidence that agents will choose better designs.
The current `compact-indexed-designs-v5` retains this guidance and adds a `choice`
column to strict Designer tables. The column is local to one request; old index
values cannot identify a previously evaluated source. This enforces selection
from the current table, but does not guarantee a feasible or optimal design.

Tests passed: 135 software methods with 87 subtests and 11 dashboard tests.
Coverage includes source-equivalent parameters, retained request charges,
skipped downstream calls, repair routing, failed tester retries, continuation,
and the dashboard's explicit `Repeated design · skipped` label.

Two new live N=32 pilots used GPT-4o, ten allowed attempts, a six-design minimum,
six-design stagnation patience, 250,000 tokens, and a $1.50 cap each:

| Method | Attempts | Distinct evaluated | Repeats skipped | Selected cycles | Generic cells | Estimated cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Single agent | 10 | 9 | 1 | 4 | 7,826 | $0.41815 |
| Four agents | 9 | 9 | 0 | 4 | 7,228 | $0.31439 |

The four-agent pilot ended under the configured stagnation rule. Both selections
passed a fresh common held-out suite after selection freeze. There were no
invalid outputs or unknown-usage reservations. Total incremental estimate:
$0.73254 across 78 requests and 251,634 reported tokens, at $2.50/M input and
$10/M output. These are pipeline checks, not evidence of statistical superiority
or a controlled before/after cost comparison.

Evidence: `build/distinct-search-validation/{live-audit,summary,heldout}.json`,
`build/continued-validation/distinct-search-tests.xml`, and the source runs
`build/live-run/run-96865822b535` and `build/live-run/run-aab2818e8d83`.

The original dashboard process failed to initialize a child Python process
before making a model request. Child runs now receive explicit null standard
input. The updated dashboard was relaunched on port 8080; both paid launches
and browser display checks succeeded, and the temporary port-8081 server was
stopped. The browser shows the completed four-agent pilot.

## Experiment freeze and concurrent admission (2026-12-01)

Freezing a selection now takes an exclusive claim at each source run, using the
same admission file as continuation. This closes the gap for manifests stored
outside the source run's directory: a continued run cannot also be frozen, and
a frozen run cannot start another development segment. Claims identify the
manifest and selection digest without rewriting the finalized run record.
The dashboard explains that held-out selections require a new session.

Claims and manifests are published as complete JSON without replacing an
existing file. Failed freeze setup releases only its newly acquired claims;
once the manifest is published, interruption preserves its protection. Held-out
evaluation reserves its output before invoking any evaluator, so concurrent
requests and interruption during the first call cannot start an adaptive rerun.
`protect_frozen_runs(manifest_path)` validates and protects legacy external
manifests without rerunning evaluation or rewriting historical results.

Validation: 146 software test methods and 87 subtests passed. Tests cover
simultaneous admission, a race after both callers pass the existence check,
interruption before/after manifest publication, failed-freeze cleanup, legacy
protection, and dashboard rejection before process launch. A real CLI sweep
comparison completed and its selected design passed held-out simulation.

Both prior distinct-search pilot selections were protected. Their run records,
manifest, summary, and held-out results remained byte-for-byte unchanged. Live
dashboard responses disable continuation while retaining selected RTL. Evidence:

- `build/continued-validation/experiment-freeze-tests.xml`
- `build/continued-validation/external-freeze-audit.json`
- `build/continued-validation/frozen-dashboard-check.json`
- `build/continued-validation/freeze-validation/compare-af9cf529d419/summary.json`

Restart verification also reproduced the port probe rejecting a recently closed
connection. It now uses the same host and address-reuse setting as the real
server. The live dashboard is running on port 8080 with these changes. This
validation made no paid model requests.

## Final-iteration Pause and Stop (2026-12-01)

A request made during the final benchmarker call previously had no subsequent
iteration boundary at which to take effect, so the run could report completed.
Finalization now checks pending control after preserving the last response,
usage, and verified incumbent. A final skipped duplicate is handled the same
way. Stop also takes precedence over a pending pause or budget stop.

The dashboard and worker share a POSIX file lock around control admission and
record finalization. A request that arrives after finalization begins waits for
the finalized record, then returns HTTP 409 instead of falsely acknowledging
an action the worker can no longer honor. Historical records remain immutable.

Validation: 150 software methods and 91 subtests passed, including a concurrent
request during finalization and paid-response accounting at the final role.
Real worker processes with Icarus/Yosys and a temporary HTTP server verified
Pause -> paused, Stop -> stopped, and a late Stop -> HTTP 409/completed. Each
retained its verified eight-cycle design and final response. No API calls were
made. Evidence: `build/continued-validation/final-control-tests.xml` and
`build/control-boundary-validation/summary.json`. The live dashboard on port
8080 was restarted with this behavior.

## Crash accounting and worker exits (2026-12-01)

AI usage now has an atomic per-run journal. A reservation must be persisted
before client setup or transport; reported usage and response identity are saved
immediately on receipt. An unsent client-setup failure releases its reservation.
A transport failure retains the reservation and blocks further calls. Dashboard
reads use the verified journal while a run is unfinished; finalized run records
remain authoritative and unchanged. Unreadable journals explicitly mark the
displayed checkpoint totals as potentially incomplete.

The dashboard records an observed worker exit in a separate sidecar and displays
unfinished records as interrupted, including after a dashboard restart. It does
not invent a completed result or enable continuation from an unfinished record.
Malformed sidecars do not hide otherwise readable checkpoints.

Validation: 158 software methods with 95 subtests and 13 dashboard tests passed.
Real subprocess tests exit abruptly before a model response and immediately after
reconciliation, proving preservation of the reservation or reported usage without
another controller checkpoint. Other tests cover failed persistence before any
client creation, transport failures, immutable finalized records and history
after dashboard state is cleared.

A fresh N=16 four-agent min-area pilot completed six attempts and 24 requests.
Its journal exactly matched finalized accounting: 47,769 tokens, an estimated
$0.14166 at configured rates. The selected design used 1,571 generic cells versus
2,220 for the baseline, with 17-cycle latency, and passed held-out simulation
after selection freeze. This is a pipeline check. Evidence:
`build/continued-validation/usage-journal-tests.xml`,
`build/usage-journal-validation/{live-audit,summary,heldout}.json`, and
`build/live-run/run-6950f3370f57`. The live dashboard was restarted on port 8080.

## Dashboard restart recovery (2026-12-01)

Dashboard launches now take a shared-directory worker lease before spawning.
The child inherits the open lock descriptor and owns its own process session,
so server exit does not release admission or interrupt the worker. A separate
short-lived state lock protects runtime identity publication and inspection.
A restarted dashboard discovers the exact scoped run and restores controls;
another server cannot launch a duplicate, even before the first checkpoint.
Ownership uses the kernel lock rather than PID polling or heartbeat guesses.

Once the lease is released, unfinished records receive an interruption sidecar
without rewriting checkpoints. An unavailable exit code stays explicitly unknown.
Finalized records remain authoritative. Stop cannot be overwritten by a later
Pause from another browser or server. Independent CLI runs are outside this
dashboard admission mechanism.

Validation includes real orphaned subprocesses during startup, final-role Pause,
worker crash, duplicate admission races, and invalid persisted identities. A
temporary HTTP dashboard launched a real N=64 hardware worker, was killed with
SIGKILL, and reconnected on restart. Duplicate Run returned 409; Pause finalized
the original, Continue created a linked segment, and Stop terminated it. Parent
bytes stayed unchanged and no API calls were made. Evidence:
`build/dashboard-restart-validation/summary.json` and
`build/continued-validation/dashboard-recovery-tests.xml`.

## Cumulative setup time and shared deadlines (2026-12-01)

Session timing now starts before strategy and evaluator initialization. Setup,
baseline checks and controller construction consume the same wall allowance as
model calls and hardware evaluation. The controller and tool runner share the
earliest deadline; model admission cannot accidentally use a later clock.
Continuation adds each segment's complete execution time to the saved total,
while time spent waiting between segments remains excluded. Older recorded
durations are preserved; new segments record `includes-initialization-v2`.

Validation: 165 software methods and 97 subtests passed. Deterministic regression
tests reproduced the previous omission, verified that 241 seconds of setup in a
300-second session prevents a new 60-second model call, and checked cumulative
setup time across continuation with a long idle interval. Two real CLI sweep
segments completed and retained their linked history. No paid calls were needed
for this fix. Evidence: `build/continued-validation/session-wall-tests.xml` and
`build/wall-validation/{first,second}/run.json`.

## Experiment source identity (2026-12-01)

New run records identify the Python package source and the Python, OpenAI SDK
and tokenizer versions. Paths are relative to the package, and credentials,
environment files and generated artifacts are excluded. Comparison plans freeze
this identity before any runs; a source/runtime change prevents the next run or
held-out phase from starting. Selection freeze rejects mixed identities, including
a mixture of identified and unversioned runs, before claiming any selections.

Continuation checks an identified parent's implementation before claiming or
evaluating a child. Existing unversioned records keep their prior compatibility
checks; continuing one records the current segment identity without pretending
to verify the implementation of its earlier history. Entirely unversioned
historical comparisons remain readable and explicitly mark source verification
unavailable.

Validation: 172 software methods and 97 subtests passed. Coverage includes
path-independent identities, exclusion of credentials/artifacts, source drift
between runs, mixed and corrupt identities, continuation admission and legacy
history. A real no-API sweep comparison at N=16,32,64 produced matching plan/run/
manifest identities and all three selections passed held-out simulation.
Evidence: `build/continued-validation/provenance-tests.xml` and
`build/provenance-validation/`.

## Atomic final record publication (2026-12-01)

Finalization previously published `frozen_at` before a second write added the
selection digest. A process exit between those writes left an apparently final
record that failed integrity verification. Final status, cumulative accounting,
selected design and digest now become visible in one atomic publication under
the control lock. Later checkpoints reject an already finalized controller.

Validation: 175 software methods and 97 subtests passed. A real subprocess exits
immediately after its first final publication; the resulting record verifies and
passes continuation preflight. Fault injection also checks that a failed final
write leaves an unfinished checkpoint and that later checkpoint attempts cannot
rewrite a finalized file. Existing concurrent Pause/Stop tests still pass. A real
CLI hardware sweep completed with a valid final digest and zero API spending.
Evidence: `build/continued-validation/atomic-finalization-tests.xml` and
`build/finalization-validation/atomic-final/run.json`.

## SDK transport and client lifecycle (2026-12-01)

Each run now lazily creates one SDK client after its first admitted reservation,
reuses it across roles, and closes it on success, failure or interruption. Each
request still carries the current timeout and its own persisted reservation.
Closing a service prevents further requests without charging another reservation.
There is no retry or model fallback change.

Validation uses the installed OpenAI SDK with an in-memory HTTP transport and a
dummy credential, so it makes no provider calls. Tests cover strict-schema request
serialization, response/model identity, 429/500/503 responses, connection failures,
timeouts, empty choices, truncated role output, per-request timeout changes, and
client closure after complete and failed CLI loops. Retryable responses produced
exactly one transport attempt; unknown usage remained reserved and blocked further
calls, while malformed paid-response simulations retained reported usage.
All 182 software methods with 104 subtests and 13 dashboard tests passed.
Evidence: `build/continued-validation/sdk-transport-tests.xml`.

## Recurring SDK and hardware integration (2026-12-01)

A focused integration test now exercises both agent methods through the real SDK,
controller, Icarus and Yosys. Provider responses are fixed in-memory fixtures;
there are no network calls, API charges or model-quality claims. Scripted lane
proposals pass exact signed arithmetic and protocol evaluation. A final-role
Pause preserves the first segment, Continue revalidates the incumbent and carries
history/accounting forward, and a final-role Stop terminates the child segment.

Both methods passed. Each case checks 12 simulated requests across two segments,
unchanged parent bytes, distinct four-role versus single-role accounting, bounded
context history, two closed SDK clients, complete reported usage with no unknown
reservations, and journal equality with the final record. The hardware selections
progressed from four to two cycles across continuation. Evidence:
`build/continued-validation/agent-session-integration.xml` (12 test methods,
including the focused integration method with two successful subtests).

The complete `scripts/check.py --require-hardware` entry point was then rerun:
11 unit, 171 offline and 8 integration methods passed, with no failures, errors
or skips. This includes the full trusted-template simulation space, synthesis
checks, protocol/arithmetic fault rejection, and recurring SDK/hardware sessions.
The 13 dashboard tests also passed. No live model calls were made. The complete
report is `build/recurring-release-validation/validation.json`; detailed output
is `build/continued-validation/full-validation.log`.

## Provider-reported model identity (2026-12-01)

Comparison validation now checks model identifiers reported by returned responses,
in addition to requested aliases and inference settings. A change stops the CLI
before another scheduled run; selection freeze also rejects mixed identifiers
before acquiring claims or exposing held-out inputs. Manifests and summaries
include the reported identifiers and response counts.

Missing legacy identifiers remain explicitly unavailable. Transport failures that
return no response do not invent an identity, and no-inference sweeps report the
check as not applicable. Verification concerns the provider's reported identifier,
not an independently verified model-weight snapshot.

Validation: 188 software methods with 104 subtests passed. Tests cover different
reported models under one requested alias, changes within a run, early comparison
termination, matching manifest/report evidence, missing legacy metadata and
transport-only reservations. Evidence:
`build/continued-validation/model-identity-tests.xml`.

## Held-out evidence integrity (2026-12-01)

New held-out files carry a content digest, including partial checkpoints. Their
frozen manifest requires that schema, so removing integrity metadata cannot
silently downgrade a new comparison. Summaries check source identities, reject
unknown outcomes and incomplete sets marked complete, and require every claimed
pass to agree with the measured status, candidate hash, latency, tool versions
and empty supplemental test suite. A contradictory evaluator response is recorded
as a failed outcome. Partial reports retain all scheduled runs in the denominator.

Older files remain readable and explicitly report `legacy_unverified` for digest
integrity; their outcome identities and measured evidence are still checked.
These digests detect content changes, not authorship or malicious replacement of
both an artifact and its digest.

Validation: 195 software methods with 111 subtests passed. Ten existing historical
comparisons passed the new consistency checks without rewriting their evidence.
Evidence: `build/continued-validation/heldout-integrity-tests.xml` and
`build/continued-validation/historical-heldout-audit.json`.

The programmatic held-out entry point also rejects any development seed and
changed evaluation settings before reserving its one-shot output or starting an
evaluator. A corrected configuration can therefore still run. Reports compare
measured settings, vector length and transaction interval with frozen evidence;
legacy passes lacking measured settings explicitly set
`heldout_settings_verified` to false. This flag describes available passing
outcomes and is separate from completeness and the scheduled denominator.

Validation: 198 software methods with 118 subtests passed. Regressions reproduced
seed reuse, reduced test counts, changed cycle limits and inconsistent measured
metadata before the fix. All ten historical comparisons retain their outcome
counts; eight verify passing settings, one has legacy missing metadata and one
has no passing outcomes. Evidence: `build/continued-validation/heldout-settings-tests.xml`
and `build/continued-validation/historical-heldout-settings-audit.json`.

## Dashboard workload and external observation (2026-12-01)

New runs can select vector lengths 16, 32 or 64 in the browser. Continue preserves
the original workload. Selected unfinished CLI runs now refresh their checkpoints
and display an explicit read-only observation banner, while dashboard-owned
workers retain control priority. External checkpoint observation does not claim
process ownership or liveness. Static responses disable caching to prevent mixed
helper/app versions after an update.

Validation: 199 software methods with 118 subtests and all 15 dashboard tests
passed. Browser verification confirmed the workload selector and observed a real
external N=64 run advance from attempt four to five without enabling Pause/Stop.
The cache fix eliminated a reproduced stale-helper runtime error on reload.
Evidence: `build/continued-validation/dashboard-observer-tests.xml`.

## Interrupt-safe request accounting (2026-12-01)

Ctrl+C before client construction completes now releases the unsent reservation.
An interrupt during transport retains the uncertain reservation, persists the
accounting block and prevents another request if a caller catches the interrupt
and reuses the service. The controller still propagates Ctrl+C after publishing
an intact interrupted record with the same usage as the journal.

Validation: regressions reproduced both interrupt gaps before the fix. All 202
software methods with 118 subtests pass, including controller finalization and
verification that no second transport starts. These tests use injected local
interrupts and make no provider calls. Evidence:
`build/continued-validation/interrupt-accounting-tests.xml`.

## Repeated comparison and release validation (2026-12-01)

The frozen-source 45-run comparison completed with all 45 selected designs passing
held-out simulation. Its 30 paid runs recorded 1,183 responses, 3,830,905 tokens and
$11.2541875 estimated API cost, with no unreconciled usage or budget stops.
All responses reported the same provider model identifier. The four-agent method
did not improve median cycle latency over the sweep in this sample. The
[report and portable evidence](docs/experiments/2026-12-01-min-cycles.md) distinguish
these optimization results from execution reliability and document rejected
actions, repeated proposals and verification limits.

The full release check passed 210 methods: 11 unit, 191 offline and 8 hardware
integration, with no failures, errors or skips. This validation made no model API
calls. Evidence: `build/allowance-release-validation/validation.json` and
`build/continued-validation/allowance-full-validation.log`.

The browser also launched an N=32 sweep and continued it from two to four attempts.
Changing the new-run length selector to 64 before Continue preserved the original
N=32 workload, and both segments incurred zero API cost. Evidence:
`build/continued-validation/gui-workload-continuation.json`.

A fresh exhaustive reference evaluated all 195 distinct sources across N=16/32/64
with no API calls. All designs passed development evaluation, and all three
selected references passed signed held-out verification. Best feasible cycle
counts were 2, 2 and 4. The reference's evaluator/template source hashes and
baseline/tool/settings/cap evidence match the 45-run study; its larger evaluation
budget is reported separately. Evidence: `build/current-exhaustive-reference/`
and `build/codex-allowance-comparison/current-reference-audit.json`.

## Read-only comparison dashboard (2026-12-01)

The dashboard now lists frozen comparisons and validates their evidence before
showing summary metrics. Reports include total scheduled/valid selections, all
run statuses, token and estimated-cost totals including unsuccessful runs, and
per-method median/range values. Partial and legacy evidence remain labeled;
corrupt evidence returns an error rather than guessed metrics. Scoped identities
support nested build directories and a dashboard pointed at one experiment root.
Viewing or refreshing a report cannot schedule model or hardware work.

Validation: 207 software methods with 118 subtests and all 18 dashboard tests
passed. Browser checks displayed the complete 45/45 study with 3,830,905 tokens
and $11.2542 rounded estimated cost, plus the separate minimum-cell study's 8/9
valid selections and failed-run cost. Reload preserved the selected experiment.
Evidence: `build/continued-validation/comparison-dashboard-tests.xml`.
