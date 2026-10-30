# Four-Agent Accelerator Design Architecture

This draft describes four agents collaborating to design and evaluate a Verilog integer dot-product accelerator. The orchestrator controls an iterative loop: propose a design, test it, measure passing candidates, then repair, explore, or stop.

Source: [Four Agent Accelerator Design Proposal](../Four%20Agent%20Accelerator%20Design%20Proposal.pdf), page 1, sections 2–4.

This is a proposed architecture, not a description of an implemented system. The `docs/` directory holds supporting project documentation.

## Architecture diagram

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

## Workflow, step by step

1. **Fix the experiment contract.** Define arithmetic behavior, RTL interface, resource cap, tests, and budgets before exploration.
2. **Generate a candidate.** The orchestrator asks the designer to improve the baseline or repair a previous attempt.
3. **Check correctness.** The tester develops diagnostic tests; the protected runner evaluates RTL against the Python reference. Agents cannot change acceptance criteria.
4. **Measure passing designs.** The benchmarker gathers cycle latency and synthesized resource counts.
5. **Choose the next action.** The orchestrator uses failures, measurements, and remaining budget to repair, explore, or finish. If no candidate satisfies correctness and resource constraints, report that outcome rather than selecting an infeasible design.

## Proposal requirements and suggested additions

The proposal specifies the four agent roles, separate contexts, deterministic correctness and budget enforcement, Verilator simulation, a Python integer reference, and Yosys resource counts. Evaluation covers dot-product lengths 16, 32, and 64 with random inputs, signed extremes, cancellation, reset, and repeated transactions. Protected tests and fixed tool settings preserve acceptance criteria.

The versioned run store is a suggested addition for reproducibility. It would retain candidate RTL, test results, tool settings, metrics, and inference cost for each attempt.

A further suggested boundary is to keep held-out test details outside agent-visible diagnostics so repeated iterations cannot tune against them. Development-test failures can provide detailed repair feedback; the precise held-out evaluation protocol still needs to be defined.

## Comparison experiments

The four-agent method, single-agent method, and parameter sweep should use the same evaluation tools, baseline, and candidate evaluation limits. The two agent methods should also share the same model and total token budget. Repeated runs compare correctness, best feasible cycle latency, failed attempts, and inference cost.

These measurements do not establish physical chip speed or energy efficiency.
