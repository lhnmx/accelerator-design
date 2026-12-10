# Spec: Four Agent Accelerator Design

**Team:** merge-minds — Ethan Yang and Minh Le

**Status:** Proposed requirements; acceptance outcomes have not yet been measured.

**Design:** [Architecture and tradeoffs](design.md)

## Overview

Build a four-agent system that automates design iteration for a bounded Verilog integer dot-product accelerator. A designer proposes RTL, a tester checks correctness and diagnoses failures, a benchmarker measures passing designs, and an orchestrator selects experiments and routes feedback. Each agent has its own context and explicit tool permissions. A deterministic Python controller enforces acceptance rules and experiment budgets.

We will evaluate whether this organization improves verified design quality or search reliability relative to a single agent and a parameter sweep. Improvement is a research outcome to measure, not a condition that permits hiding an unsuccessful comparison.

## Hardware contract

The following is the proposed initial contract to implement and freeze with the baseline. All methods use it unchanged during the comparison.

| Signal or parameter | Meaning |
| --- | --- |
| `N` | Compile-time vector length: 16, 32, or 64. |
| `clk`, `reset` | Single rising-edge clock; synchronous active-high reset with priority over all other actions. |
| `a[8*N-1:0]`, `b[8*N-1:0]` | Packed vectors. Element i occupies bits `8*i +: 8` and is interpreted as a signed two's-complement value in [-128, 127]. |
| `start` | A rising edge accepts a request exactly when reset is low, start is high, and busy was low immediately before that edge. No edge detection of start itself is required. |
| `busy` | High after acceptance and during computation; low after reset or completion. Starts while busy are ignored, including at the completion edge. |
| `done` | High for exactly the cycle following the completion edge; otherwise low, including after reset and a newly accepted start. |
| `result[31:0]` | Signed exact sum of elementwise products from the captured vectors; valid at done and stable until the next accepted start or reset. Reset clears it to zero. |

After acceptance, changes to the input ports must not affect the operation. Reset cancels the operation and clears busy/done; no stale completion may appear afterward. The environment asserts reset before the first transaction. The harness drives inputs before an edge and samples outputs after sequential updates settle.

For a candidate at a fixed N, latency must be a positive integer L independent of input values. A request accepted at edge 0 completes at edge L. The earliest next acceptance is edge L+1; measure the transaction interval separately and report throughput in transactions per cycle. Every operation must complete within the frozen cycle timeout. Generated clocks, inferred latches, simulation-only behavior, and tool-specific functional branches are outside the permitted RTL subset.

Products and accumulation must preserve signed values without truncating the mathematical result. At N=64 the possible sum lies between -1,040,384 and 1,048,576, which fits the required 32-bit output. The implementation may use narrower internal representations if all permitted inputs remain exact.

## Functional Requirements

| ID | Requirement |
| --- | --- |
| FR-01 | Compute an exact signed 32-bit dot product from two signed 8-bit input vectors, with compile-time lengths 16, 32, and 64. Begin with a verified length-16 sequential baseline. |
| FR-02 | Implement the hardware contract above, including signed element packing, synchronous reset priority, busy-start rejection, fixed positive latency, and completion/result timing. |
| FR-03 | Run designer, tester, benchmarker, and orchestrator in separate contexts. Supply a frozen specification, bounded role inputs, and structured outputs. |
| FR-04 | Expose controlled internal operations to create immutable candidates, test them, measure passing candidates, retrieve evidence, and select feasible results. No public API or graphical interface is required. |
| FR-05 | Check candidates using a protected Python integer reference and Verilator harness. Cover zeros, signed extremes, alternating signs, cancellation, seeded random vectors, reset during execution, busy starts, input capture, output stability, and repeated transactions. |
| FR-06 | Let the tester propose supplemental input vectors/protocol actions and return counterexamples. Validate them against the contract and compute expected answers in trusted code. Agents cannot change the fixed suite, reference, benchmark inputs, parser, or executable test harness. |
| FR-07 | Measure only candidates with matching correctness passes and valid synthesis. Use Verilator for cycles and a pinned full Yosys flow for gate-level resource counts, including storage/control and a per-cell-type breakdown. Reject unresolved or unmapped logic. Bind results to candidate, evaluation configuration, and supplemental-suite hashes. |
| FR-08 | The controller maintains minimum cycle latency subject to `cap(N) = ceil(alpha * baseline_resources(N))`, with one pilot-chosen alpha >= 1. Preserve the incumbent on ties; reject orchestrator selections inconsistent with this ranking. Fail setup if the baseline is invalid or over cap. |
| FR-09 | Enforce candidate, aggregate token, tool/time, retry, and spending limits in controller code. Count malformed, duplicate, repaired, and failing candidates; charge all inference retries and role handoffs to shared usage. Baseline validation is common setup outside the search allowance and reported separately. |
| FR-10 | Save source snapshots, parent hashes, role decisions, test seeds, tool versions, settings, statuses, metrics, usage, and termination reasons in compact experiment records. Distinguish invalid designs from infrastructure failures. |
| FR-11 | Compare four-agent, single-agent, and parameter-sweep methods using the same baseline, contract, fixed tests, synthesis settings, cap, and candidate limit. Match model, inference settings, and aggregate token allowance across agent methods. Freeze sweep configurations; apply any template-only fallback to both agent methods. |
| FR-12 | Start runs from fresh contexts and the common baseline. Freeze all comparison selections before revealing held-out results; keep held-out cases inaccessible to optimization agents. A final failure permits neither repair nor candidate replacement. Report invalid and incomplete runs in the full scheduled-run denominator. |
| FR-13 | Distinguish repair from exploration: repairs name a recorded failed parent and its feedback; exploration begins with the current best. Snapshot and log every proposed change before testing. |

## Non-Functional Requirements

- **Reproducibility:** Pin simulation/synthesis versions, top module, includes, parameters, commands, mappings, and allowed cell types; record seeds, model settings, baseline hashes, and human interventions. Re-running fixed candidate measurements must reproduce cycles/resources under the same environment. Candidate or evaluation changes by a human are reported separately as assisted runs.
- **Isolation:** Restrict agent writes to authorized candidate paths and declarative supplemental cases. Protect reference/tests/parser/settings, reject path/include escapes, and deny access to held-out cases. Run build tools without credentials/network access and under resource limits. Compiler diagnostics are data, not agent instructions.
- **Bounded execution:** Reserve tokens/cost before each model call, including orchestration; reconcile reported usage without double-counting reasoning. Missing usage retains its reservation, and unsafe-to-budget calls stop the run. Freeze the pricing/accounting policy and distinguish estimated from reported charges. Bound tool calls, wall time, subprocess duration, retries, and invalid actions; preserve completed evidence on failure.
- **Auditability:** Tool-generated values, candidate identity, and selection rationale must be inspectable without raw model sessions. Record unavailable usage/cost instead of inventing values.
- **Credential handling:** Use environment variables; keep credentials, raw sessions, generated datasets, and build products out of commits. Confirm the model provider/model and spending limits with the team before real API experiments.
- **Measurement validity:** Use consistent simulation/synthesis functionality and a protected lint policy that agents cannot suppress. Report cycles, sustainable transaction interval, and mapped generic gate counts as distinct metrics. Fewer cycles may require a longer combinational path; do not infer physical speed, power, energy, or chip area from these proxies.

## Acceptance Criteria

| ID | Completion evidence |
| --- | --- |
| AC-01 | A hand-checked sequential baseline passes the frozen arithmetic/protocol suite for all evaluation lengths and reproduces cycle/resource measurements. Check signed packing, input mutation after capture, continuous start, completion-edge starts, reset priority/cancellation, one-cycle done, output stability, and latency across different inputs. |
| AC-02 | Deliberately incorrect arithmetic, busy-start handling, reset behavior, and simulation/synthesis divergence are rejected. Failing, timed-out, over-cap, or unmapped candidates cannot be selected. Changing source, workload, suite, or tool configuration invalidates mismatched prior evidence. |
| AC-03 | One end-to-end demo shows a bounded proposal, immutable RTL snapshot, protected test result, measured cycles/resources, and a selection or rejection with rationale. Role contexts are separate. |
| AC-04 | Controlled offline cases exercise candidate/token/dollar exhaustion, missing usage, tool timeout, repeated tool failure, malformed actions, and explicit stop. Verify all roles/retries are charged, duplicates consume attempts, no action exceeds its reserved allowance, and the incumbent/termination record survives. |
| AC-05 | A pilot report freezes alpha, baseline metrics, candidate/token/dollar limits, pricing/accounting rules, model settings, tool/wall-time limits, lint/mapping policy, retries, test counts/seeds, sweep space, and matrix. Proposed pilot limits are 20 candidates and 50,000 aggregate model tokens per agent run, subject to confirmation. |
| AC-06 | The planned comparison covers lengths 16/32/64 and five independent runs per method, with five candidate orders for a budget-limited sweep. If the sweep enumerates its whole space, report one deterministic sweep per workload. Any scope reduction is frozen and disclosed before the main runs. |
| AC-07 | Selection timestamps/hashes precede the release of all held-out outcomes. The report includes every scheduled run, success/failure counts, medians/ranges for valid feasible designs, baseline-relative cycle improvement including zero gains, resources, development progress, tokens, tool calls, time, available cost, and human interventions. Equal caps and actual usage are reported separately. |
| AC-08 | Final delivery includes executable controller/roles, reference/tests, baseline and selected RTL, reproducible commands, compact evaluation evidence, technical explanation, team contributions, and demo material. Implementation and experiment evidence reside in the designated team submission folder; the design document and specification reside in `final-project/design/` for the design submission. |
| AC-09 | A controlled repair uses the failed parent's hash and feedback without losing the incumbent. A worse or tied candidate cannot displace the best. Supplemental cases obtain expected answers from the trusted reference, and agents cannot substitute benchmark inputs or alter protected code. |

A complete implementation and honest comparison satisfy the project delivery goal even if the four-agent system does not outperform the baselines. Any improvement claim must identify the workload, resource cap, matched budget, correctness outcome, and repeated-run evidence.

## Out of Scope

- Hardware beyond the bounded integer dot-product accelerator for the core study.
- Full GPU design, fabrication, board deployment, or external memory-system optimization.
- Approximation, precision changes, multiple operations in flight, data-dependent latency, or modifications to the fixed acceptance criteria during a comparison.
- Formal equivalence proofs and physical timing, power, or energy claims.
- Optional second workloads, FPGA deployment, or fixed-orchestrator ablation until the core comparison is complete.
