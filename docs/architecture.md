# Accelerator Design Architecture

## Implemented system

The dashboard and CLI run a bounded, recurring search for a signed integer
dot-product accelerator. Four-agent mode makes sequential calls with separate
Orchestrator, Designer, Tester and Benchmarker histories. Single-agent mode uses
one shared history for the same tasks. A deterministic controller owns budgets,
generated RTL, measurements, feasibility and selection.

The diagram shows a passing-candidate iteration:

```mermaid
flowchart TD
    UI["Dashboard or CLI"] --> BASE["Validate baseline<br/>Revalidate saved incumbent on Continue"]
    BASE --> GATE{"Control, budget and<br/>stopping checks"}
    GATE -->|"Continue search"| O["Orchestrator<br/>Suggest explore or repair"]
    O --> D["Designer<br/>Choose architecture parameters"]
    D --> RTL["Controller<br/>Generate trusted RTL and skip repeats"]
    RTL --> T["Tester<br/>Suggest supplemental input vectors"]
    T --> E["Icarus and Yosys<br/>Check arithmetic/protocol<br/>Measure cycles, cells and logic depth"]
    E --> S["Controller<br/>Validate evidence and update incumbent"]
    S --> B["Benchmarker<br/>Interpret measured results"]
    B --> GATE
    GATE -->|"Pause, Stop or automatic finish"| F["Finalize segment<br/>Selected RTL, history, usage and digest"]
    F -->|"Continue an eligible segment"| BASE
    classDef agent fill:#dbeafe,stroke:#2563eb,color:#172554
    class O,D,T,B agent
```

The Designer supplies lane count, topology, pipelining, storage mode and adder
type. The controller renders the source from trusted templates. The Tester can
add up to eight validated input-vector pairs; fixed acceptance tests remain in
force. Icarus runs the simulation, and Yosys produces the resource and depth
measurements. Benchmarker text cannot change those measurements or the winner.

Failures follow explicit paths. A repeated RTL hash consumes an attempt but skips
the Tester, hardware tools and Benchmarker. A failed or infeasible evaluation can
receive a Tester diagnosis for the next repair decision. Correct but infeasible
designs still receive measurement interpretation. Infrastructure failures stop
the run. Malformed replies retain their usage and any already verified results.

### Recurrence and controls

- The loop repeats within one session until a hard limit, user control, or
  configured stopping condition applies. Target and stagnation stops require
  the configured minimum distinct exploration; hard limits still take priority.
- **Pause** finishes the current operation and saves a finalized segment.
  **Continue** creates a linked segment, revalidates the incumbent, and restores
  bounded context, attempts and cumulative usage. Compatible completed and
  budget-stopped segments can also continue.
- **Stop** is terminal. A held-out selection freeze also disables continuation.
  A changed implementation or insufficient remaining process budget requires a
  new session. A dashboard restart with the same build directory reconnects to
  its active worker.
- Token, estimated dollar, wall-time and hardware-call limits are separate.
  Each model request must fit its reservation before transport starts. Dollars
  remaining alone do not guarantee that another request can run.

This is a recurring loop inside a bounded session. Periodic scheduling of future
sessions is not implemented. A normal passing attempt uses four role calls;
diagnosis, rejected actions and skipped repeats can change that count and cost.

### Saved evidence and comparisons

Each segment stores generated candidates, attempts, contexts and the selected
design in its own directory. Usage reservations are journaled before requests.
Final records include their integrity digest in one atomic publication, and
continuation leaves the parent record unchanged.

Comparison plans fix methods, workload lengths, seeds, constraints, inference
budgets and implementation identity. Every selection is frozen before held-out
evaluation, which is reserved against concurrent or adaptive reruns. Reported
cycles, generic cells and logic depth are proxies for design comparison; they do
not establish physical clock frequency, silicon area or energy efficiency.

Implementation details and validation evidence: [IMPLEMENTATION.md](../IMPLEMENTATION.md).
Demo commands and controls: [dashboard guide](../dashboard/README.md).

## Original proposal (historical)

This draft describes four agents collaborating to design and evaluate a Verilog integer dot-product accelerator. The orchestrator controls an iterative loop: propose a design, test it, measure passing candidates, then repair, explore, or stop.

Source: [Four Agent Accelerator Design Proposal](../Four%20Agent%20Accelerator%20Design%20Proposal.pdf), page 1, sections 2–4.

The following diagram preserves the proposed architecture. The implemented
system above uses trusted-template generation and Icarus, and assigns measurement
and selection authority to deterministic code.

### Proposal architecture diagram

Blue boxes are agents; gray boxes are deterministic tools. Dashed connections show suggested supporting infrastructure.

```mermaid
flowchart TB
    SPEC["Experiment specification<br/>Dot-product lengths: 16, 32, 64<br/>Fixed interface, resource cap, and budgets"]

    subgraph AGENTS["Four-agent design loop · separate contexts"]
        O["Orchestrator<br/>Select experiments and route feedback<br/>Decide: repair, explore, or stop"]
        D["Designer<br/>Propose and edit Verilog RTL"]
        T["Tester<br/>Develop tests and diagnose failures"]
        B["Benchmarker<br/>Measure passing candidates"]
    end

    subgraph TOOLS["Deterministic evaluation · fixed acceptance criteria"]
        V["Correctness runner<br/>Verilator + Python integer reference<br/>Protected acceptance tests"]
        G{"Correctness<br/>passed?"}
        M["Measurement runner<br/>Cycle latency from simulation<br/>Resource counts from Yosys"]
        E["Budget enforcement<br/>Candidate evaluations and token usage"]
    end

    R[("Suggested: versioned run store<br/>RTL, test results, tool settings,<br/>metrics, and inference cost")]
    OUT["Selected feasible design<br/>RTL + correctness evidence<br/>Latency, resource counts, and cost"]

    SPEC --> O
    SPEC --> V
    SPEC --> M

    O -->|"Design or repair task"| D
    D -->|"Candidate RTL"| T
    T -->|"Candidate + development tests"| V
    V --> G
    G -->|"Fail: diagnostic evidence"| T
    T -->|"Failure diagnosis"| O

    G -->|"Pass: verified candidate"| B
    B -->|"Request measurements"| M
    M -->|"Latency + resource counts"| B
    B -->|"Results + resource-cap status"| O

    E -->|"Enforce limits"| O
    O -->|"Stop and select"| OUT

    D -.-> R
    V -.-> R
    M -.-> R
    O -.-> R

    classDef agent fill:#dbeafe,stroke:#2563eb,color:#172554
    classDef tool fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef suggested fill:#fff7ed,stroke:#ea580c,color:#7c2d12
    class O,D,T,B agent
    class V,G,M,E tool
    class R suggested
```

### Proposed workflow, step by step

1. **Fix the experiment contract.** Define arithmetic behavior, RTL interface, resource cap, tests, and budgets before exploration.
2. **Generate a candidate.** The orchestrator asks the designer to improve the baseline or repair a previous attempt.
3. **Check correctness.** The tester develops diagnostic tests; the protected runner evaluates RTL against the Python reference. Agents cannot change acceptance criteria.
4. **Measure passing designs.** The benchmarker gathers cycle latency and synthesized resource counts.
5. **Choose the next action.** The orchestrator uses failures, measurements, and remaining budget to repair, explore, or finish. If no candidate satisfies correctness and resource constraints, report that outcome rather than selecting an infeasible design.

### Proposal requirements and suggested additions

The proposal specifies the four agent roles, separate contexts, deterministic correctness and budget enforcement, Verilator simulation, a Python integer reference, and Yosys resource counts. Evaluation covers dot-product lengths 16, 32, and 64 with random inputs, signed extremes, cancellation, reset, and repeated transactions. Protected tests and fixed tool settings preserve acceptance criteria.

The versioned run store is a suggested addition for reproducibility. It would retain candidate RTL, test results, tool settings, metrics, and inference cost for each attempt.

A further suggested boundary is to keep held-out test details outside agent-visible diagnostics so repeated iterations cannot tune against them. Development-test failures can provide detailed repair feedback; the precise held-out evaluation protocol still needs to be defined.

### Proposed comparison experiments

The four-agent method, single-agent method, and parameter sweep should use the same evaluation tools, baseline, and candidate evaluation limits. The two agent methods should also share the same model and total token budget. Repeated runs compare correctness, best feasible cycle latency, failed attempts, and inference cost.

These measurements do not establish physical chip speed or energy efficiency.
