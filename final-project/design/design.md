# Design Doc: Four Agent Accelerator Design

**Team:** merge-minds — Ethan Yang and Minh Le

**Status:** Proposed architecture; implementation and experimental results are not established by this document.

## Context and scope

We are building an agent system that iteratively designs, tests, and measures a small Verilog integer dot-product accelerator. Hardware exploration requires repeated changes to arithmetic, storage, and control logic; a faster candidate is useful only if it still satisfies the same functional specification. Our research question is whether separating design, testing, benchmarking, and experiment selection improves verified results enough to justify the coordination cost under a fixed budget.

The starting target computes the sum of elementwise products of two signed 8-bit vectors and returns an exact signed 32-bit result. Vector length is a compile-time parameter: develop first at 16, then evaluate 16, 32, and 64. Candidate changes may alter multiplier reuse, 1/2/4/8 arithmetic lanes, reduction structure, pipelining, and control implementation. Input storage and control count toward synthesized resources; external data movement is outside the measurement boundary.

This document develops the existing [project plan](../../studio/final-project/submission/merge-minds/Four%20Agent%20Accelerator%20Design%20Project%20Plan.docx) and [proposal](../../studio/final-project/submission/merge-minds/Four%20Agent%20Accelerator%20Design%20Proposal.docx). The companion [specification](spec.md) defines requirements and acceptance criteria.

## Goals and non-goals

**Goals**

- Execute a reproducible propose, test, measure, and select loop with four separate agent contexts.
- Preserve functional and protocol correctness through a protected reference model and acceptance harness.
- Minimize start-to-done cycle latency under a resource cap frozen for each workload after the pilot.
- Preserve the best verified feasible candidate and explain every selection using tool-produced evidence.
- Compare the four-agent system with a single agent and a parameter sweep under matched candidate limits; match model and aggregate token caps for both agent methods.

**Non-goals**

- Full GPU design, general hardware generation, fabrication, or board deployment.
- Approximate arithmetic, changed precision, or changes to the workload to improve scores.
- Claims about clock frequency, physical chip area, power, or energy from generic synthesis counts and cycle measurements.
- Guaranteed improvement or formal equivalence for every possible execution.

## The actual design

A Python controller owns experiment state, permissions, tool execution, and budget enforcement. The orchestrator chooses experiments, but deterministic code decides whether a candidate can advance to measurement or selection. Agents exchange structured summaries and immutable candidate identifiers instead of unrestricted shared conversations.

| Role | Inputs and responsibility | Allowed changes and outputs |
| --- | --- | --- |
| Designer | Explicit parent candidate, frozen specification, bounded objective, and repair feedback; propose one bounded RTL change with an expected tradeoff. | Edit candidate RTL in an isolated workspace; return parent hash, source files, change summary, and hypothesis. Repairs use the failed candidate as parent; exploration starts from the current best. |
| Tester | Candidate, specification, and development failures; diagnose arithmetic and protocol errors. | Propose development test inputs and request fixed-harness runs; return counterexamples and diagnosis. The trusted wrapper computes expected outputs and pass/fail. Cannot edit the reference or acceptance suite. |
| Benchmarker | Candidate that passed correctness checks; interpret synthesized resources and measured cycles. | Invoke approved measurement tools; return tool records and interpretation. Cannot supply or override numeric results. |
| Orchestrator | Ledger, remaining budget, current best, and role summaries; choose repair, exploration, acceptance, or stop. | Request permitted actions and record rationale. Cannot bypass correctness, resource caps, permissions, or budgets. |

Separate contexts are a design hypothesis, not evidence of better performance. Use the same model and inference settings for all four roles and the single-agent comparator. Keep one candidate evaluation in flight per run; the four roles are a division of responsibility, not a requirement for concurrent execution. The provider and model remain unselected for this project until the team explicitly confirms them.

### System-context diagram

```mermaid
flowchart TD
    H[Team freezes specification and evaluation settings] --> C[Python controller and budget guard]
    C <--> O[Orchestrator context]
    O --> D[Designer context]
    D --> S[Immutable RTL snapshot]
    S --> T[Tester context and protected simulation wrapper]
    R[Protected Python reference and fixed tests] --> T
    T -->|Failure and counterexample| O
    T -->|Pass for this snapshot| B[Benchmarker context and measurement wrapper]
    B --> V[Verilator cycle measurement and Yosys synthesis]
    V --> L[Controller-owned experiment ledger]
    T --> L
    L --> O
    C --> F[Selected feasible candidate]
    F --> E[Held-out evaluation after selection]
```

### Hardware contract

The [specification's hardware contract](spec.md#hardware-contract) is authoritative for ports, vector packing, reset, and edge timing. Use a single rising-edge clock, synchronous active-high reset, packed vectors containing signed 8-bit elements, and an exact signed 32-bit result. Capture inputs at an idle start; reset takes precedence and cancels work. A completion edge cannot also accept a new transaction. Sample outputs after sequential updates settle.

For the initial scope, require a fixed positive cycle latency for a given candidate and vector length, independent of input values. If start is accepted at edge 0 and done appears at edge L, latency is L cycles. The earliest next accepted start is edge L+1; measure that transaction interval separately and report its reciprocal as transactions per cycle. This is a cycle-level comparison: fewer cycles may require a longer combinational path, so the result does not establish higher clock speed or lower elapsed hardware time.

### Correctness and measurement boundaries

Use three distinct test groups. The fixed development suite provides common correctness gates and repair feedback for every method. Tester-generated cases are supplemental, schema-validated input vectors and protocol actions; the trusted wrapper supplies expected results from the reference. Agents cannot supply executable test code, expected answers, scoring logic, or benchmark inputs. Record each supplemental suite's hash so an old pass cannot validate a different suite.

The held-out suite has separate seeds and cases, with contents inaccessible to optimization roles. Freeze every run's final selection before revealing any held-out results for the comparison. Start each independent run from the same baseline and fresh agent contexts; do not share candidate histories or diagnostic results across runs. This keeps later runs from learning from earlier final evaluations.

The default resource metric is the total number of generic gate-level cells, including storage and control, after a pinned full Yosys synthesis flow. Save the per-cell-type breakdown as well. Do not use a count of arbitrary-width RTL operators as the resource score; Yosys distinguishes those coarse cells from mapped gate-level cells. [Yosys technology mapping](https://yosyshq.readthedocs.io/projects/yosys/en/latest/using_yosys/synthesis/techmap_synth.html) describes this distinction. Freeze the top module, parameters, commands, mapping options, and allowed final cell types. Reject unresolved modules, black boxes, unmapped operators, inferred latches, and combinational loops. A library-based area metric is an alternative only if adopted consistently before the main comparison.

Use the same source snapshot, includes, parameters, and declared functionality for simulation and synthesis. Reject candidate-supplied build flags, simulation-only behavior, external file access, and tool-specific functional branches. The protected lint policy treats width, signedness, latch, and undriven-signal issues as failures; candidate comments cannot disable checks. The [Verilator warning reference](https://verilator.org/guide/latest/warnings.html) documents these diagnostics and suppression mechanisms. Build policy enforcement is a separate gate from passing arithmetic examples.

### Tool interfaces

There is no public web API in scope. Agents still need a narrow internal interface, which we will build around the simulation and synthesis tools rather than granting unrestricted shell access.

| Proposed operation | Contract |
| --- | --- |
| `create_candidate(parent_hash, rtl_files, hypothesis)` | Validate permitted paths, snapshot source, and return an immutable candidate hash. |
| `test_candidate(candidate_hash, supplemental_suite_id)` | Always run the frozen development suite; validate supplemental inputs and compute expected answers in trusted code. Return structured status and counterexamples. |
| `measure_candidate(candidate_hash, config_id)` | Require a matching correctness pass; run synthesis and cycle measurements with frozen settings. |
| `get_result(candidate_hash)` | Read controller-generated test records, metrics, and failure summaries. |
| `select_candidate(candidate_hash)` | Validate the orchestrator's request against the controller-maintained best feasible candidate; reject a worse, failed, stale, or unmeasured choice. |

These names describe a proposed contract, not existing functions. Each result includes run ID, candidate hash, evaluation-configuration hash, supplemental-suite hash where applicable, tool versions, status, and artifact references. The configuration identifies the workload, fixed suites, reference, wrapper, parser, and synthesis settings. Distinguish compilation errors, functional failures, timeouts, synthesis failures, and infrastructure errors; missing metrics are never treated as zero. Only the evaluation runner can invoke the held-out suite after all final selections are frozen, and its failures do not trigger further optimization.

### Data storage

Keep implementation and experiment evidence under `studio/final-project/submission/merge-minds/`. The design document and specification reside in `final-project/design/` as required by the design submission instructions. Use controller-owned JSON/JSONL records for the experiment ledger, immutable source snapshots for candidates, and small Markdown summaries for human review. Each candidate records its parent hash, source hash, role decisions, development test seeds, tool/configuration versions, statuses, measured cycles, resources, and selection rationale.

Run records also capture the method, workload, baseline, resource cap, model configuration without credentials, candidate limit, aggregate token allowance, wall-clock/tool limits, usage, reported API cost, and termination reason. Report unavailable usage or cost explicitly. Keep build outputs, generated test vectors, and raw sessions in the submission's ignored `work/` directory; commit seeds/generators, curated source, and compact evidence. Record counterexamples as small summaries rather than committing generated datasets.

### Controller flow and selection

```text
validate frozen configuration and a passing baseline within the resource cap
best = baseline
while experiment and inference budgets permit:
    action = guarded_model_call(orchestrator, ledger, best, remaining_budget)
    if action is stop: break
    validate action; repair requires a recorded failed candidate
    parent = ledger[action.failed_parent_hash].candidate if repair, otherwise best
    feedback = recorded failure for parent if repair, otherwise bounded objective
    reserve a candidate attempt before requesting a proposal or repair
    candidate = guarded_model_call(designer, parent, action, feedback)
    if proposal is invalid: record failed attempt and diagnostic; continue
    freeze source and record candidate hash
    supplemental_inputs = guarded_model_call(tester, candidate, specification)
    correctness = trusted_wrapper.check(candidate, supplemental_inputs)
    if correctness fails:
        record failure and bounded repair feedback
        continue
    metrics = trusted_wrapper.measure(candidate)
    if measurements fail:
        record explicit failure
        continue
    if resource cap is met and latency is lower than best:
        best = candidate
    record decision and remaining budgets
    interpretation = guarded_model_call(benchmarker, metrics)
    record interpretation and updated usage for the next orchestrator decision
freeze best and termination record
after all comparison selections are frozen: run held-out evaluation
```

The pseudocode abbreviates error paths: every model call and tool operation passes through the same controller budget/error guard. A failed model response or invalid action receives only the configured bounded retries, then ends the run with a recorded reason. Valid numeric measurements remain evidence even if a later interpretation call fails; agent prose cannot change the selection ranking.

Retain the current best on a latency tie; show resource tradeoffs separately. Repair proposals, duplicate proposals, malformed proposals, and compilation/testing/synthesis failures consume candidate attempts. A cached result may avoid rerunning an identical snapshot/configuration/suite, but does not refund its attempt. Transient tool retries keep the same snapshot and are separately bounded and counted in tool/time usage; inference retries also consume token/cost allowance. Baseline validation is shared setup outside the search candidate allowance, with its cost recorded separately. All methods receive that same validated baseline for free.

Before every model call, reserve input tokens plus the permitted maximum completion allowance and a conservative monetary amount using frozen model pricing. Define the token accounting to include input, output, cached-input treatment, and reported reasoning without double counting; include every role, retry, and handoff. Reconcile provider usage afterward. Unknown usage retains its reservation; stop if a safe next reservation cannot be established. Distinguish these cost estimates from provider-reported charges. Reserve enough wall time for tool timeouts and terminate child processes on expiry. Stop on exhausted budget, repeated failures under configured limits, or an orchestrator stop decision. Preserve the verified baseline if no better feasible design is found; fail setup if the baseline is invalid or over cap.

### Evaluation

Compare the four-agent system, a single agent with the same tools, and a predefined parameter sweep. Share the specification, initial baseline, synthesis configuration, per-workload resource cap, and maximum candidate evaluations. Count orchestrator and handoff tokens in the agent methods' aggregate allowance. The sweep has no inference cost; report that explicitly.

The project plan proposes pilot limits of 20 candidate evaluations and 50,000 aggregate model tokens per agent run. These are provisional. Freeze final candidate, token, dollar, wall-time, tool-call/time, and retry limits after the pilot and before the main comparison. Use `cap(N) = ceil(alpha * baseline_resources(N))`, with one pilot-chosen `alpha >= 1` across workloads, so every validated baseline is feasible. Select alpha to permit meaningful alternatives within affordable runtime; do not tune it to favor a method after seeing comparison results.

Freeze the parameter sweep's template, legal configurations, and order seeds. Its initial implementation must correspond to the common sequential baseline; report template engineering effort separately. Both agent methods receive the same starting files and design options. If the fallback restricts editing to template parameters, apply the restriction to both agent methods before comparison. Match fixed test seeds and tool settings across methods for each repetition, record model seed support where available, and interleave method execution to reduce ordering effects. Model runs are not promised to reproduce bit for bit.

Target five independent runs for each of three methods at each of three lengths: 45 runs. Randomize the candidate order for each budget-limited sweep run; if the full space is enumerated, report one deterministic sweep per workload (33 total runs). If cost requires reduced scope, reduce workload count before repeatability and freeze the revised matrix before the main comparison. Record all failures and human interventions; candidate or evaluation changes by a human move that run into a separately labeled assisted category.

Report held-out success counts over all scheduled runs alongside medians and ranges of feasible latency, resources, tool calls, tokens, wall time, and cost. For valid final designs, report cycle improvement as `100 * (baseline_cycles - final_cycles) / baseline_cycles`, retaining zero-improvement outcomes. Mark incomplete or invalid runs explicitly rather than dropping them from the denominator. Label progress curves as development-verified; only final selections receive held-out evaluation. A held-out failure invalidates the final design for performance comparison, remains in failure counts, and permits no repair or replacement with a different candidate. Five runs provide descriptive evidence rather than a strong statistical claim.

## Alternatives considered

- **Single agent:** simpler coordination and fewer handoffs, but design and critique share one context. Keep this as an experimental baseline rather than assuming it is worse.
- **Fixed pipeline:** easier to reproduce and cheaper to coordinate, but cannot adaptively choose between repair, exploration, and stopping. A fixed orchestrator is an optional ablation after the core comparison.
- **Parameter sweep:** predictable, requires no model calls, and tests whether predefined architectural choices already explain the gains. It cannot propose changes outside its template.
- **Validated template instead of open-ended RTL edits:** restricts the design space but reduces compilation failures. Use this fallback if free-form generation prevents a reproducible end-to-end loop; freeze and disclose any scope change before the main experiment.

## Cross-cutting concerns

**Trust and permissions.** Keep the reference model, fixed tests, metric parser, and evaluation settings outside agent write access; deny optimization roles read access to held-out cases. Validate paths and includes, reject symlink escapes, and run generated RTL/build tools with bounded resources and no credentials or network access. Treat compiler output as diagnostic data, not instructions to agents. The controller owns pass/fail and metrics; agent prose cannot override them.

**Reproducibility and observability.** Pin tool versions and settings, preserve candidate hashes and seeds, and make failure summaries actionable. Hash the acceptance configuration before and after runs to detect changes. Generic Yosys cell counts are a resource proxy, not physical area; only use mapped area if a target library is fixed and recorded consistently.

**Cost and secrets.** Keep credentials in environment variables and out of prompts, ledgers, and committed files. Obtain explicit team confirmation of the provider/model and spending limits before executing API experiments. Charge retries and coordination to the same run budget.

**Lessons from existing work.** [Studio 05](../../studio/studio-05/submission/merge-minds/EXPLANATION.md) demonstrates code-enforced tool permissions. [Studio 06](../../studio/studio-06/submission/merge-minds/IMPLEMENTATION.md) provides patterns for isolated contexts, shared budget accounting, bounded retries, and compact evidence. Reuse these patterns after reviewing their fit; the research pipeline is not an implemented hardware controller. Its [evaluation](../../studio/studio-06/submission/merge-minds/EXPLANATION.md) also motivates reporting coordination overhead and actual usage alongside quality.

## Implementation sequence and open decisions

1. Freeze the length-16 hardware contract, build a hand-checked sequential baseline, and validate repeatable simulation and synthesis.
2. Build protected tests, metric parsing, candidate snapshots, and controller guards. Deliberately introduce arithmetic and protocol bugs to confirm rejection.
3. Connect the four role contexts and complete one bounded propose/test/measure/select loop.
4. Add the single-agent baseline and parameter sweep; pilot and freeze the evaluation configuration.
5. Run the comparison, evaluate final candidates on held-out tests, analyze failures and cost, and prepare the December 11 demo.

Before API experiments, confirm provider/model, spending limit, human task owners, pinned tool environment, baseline measurements, alpha, test counts/seeds, timeout/retry values, sweep grid, and the final experiment matrix. Record these in a versioned run configuration rather than leaving them as implicit defaults. Commands must accept `--team merge-minds` and place evidence inside this submission. The submitted plan's dates are targets; this document does not claim those milestones have been completed.
