# Accelerator simulation starter

A small signed integer dot-product accelerator, simulated locally with Icarus
Verilog and inspected visually with [Surfer](https://app.surfer-project.org/).
This is a class-project starter, not the four-agent system or a complete evaluation harness.

## Setup

On macOS with Homebrew:

```sh
brew install icarus-verilog
```

This project uses **uv** with Python 3.14, configured in `.python-version` and
`pyproject.toml`. Run `uv sync` on a fresh checkout; `uv run` uses the project
environment automatically, so no manual activation is needed. The simulation
script uses only the Python standard library. Icarus is a separate system tool
installed through Homebrew, not a Python dependency.

## Run and view

From this repository:

```sh
uv run python scripts/simulate.py --view
```

This compiles the circuit, runs self-checking tests, generates
`build/n16/waveform.vcd`, and opens Surfer in your default browser.
Browser security means the script does not automatically choose the local file.

1. Drag `build/n16/waveform.vcd` from Finder into Surfer (or use File → Open file).
2. Expand `tb_dot_product`, then `dut` in the hierarchy.
3. Add `clk`, `reset`, `start`, `busy`, `done`, `index`, `a_element`,
   `b_element`, `product`, `accumulator`, and `result` to the waveform view.
4. Zoom to fit. Use signed decimal formatting for arithmetic signals.
5. Look for the rising edge where `start` is high and `busy` was low.
   Sixteen clocks later, `done` rises and `result` is **272**.

The visible demo computes `1*2 + 2*2 + ... + 16*2`. The running sum is
`2, 6, 12, 20, ... 272`. External inputs are cleared after acceptance to test
that the accelerator actually captured them; inspect `a_element` and `b_element`
inside `dut` for the captured operands. `start` stays high during computation
to verify that busy starts, including the completion edge, are ignored.

Only this first transaction is recorded in the waveform. The rest of the tests
run without tracing to keep the visual example small.

To reveal the generated file in Finder:

```sh
open -R build/n16/waveform.vcd
```

## Test commands

```sh
uv run python scripts/simulate.py            # N=16
uv run python scripts/simulate.py --length 32
uv run python scripts/simulate.py --all      # N=16, 32, 64
```

Failures return a nonzero exit code. Each run writes a console log and a small
`result.json` under `build/nN/`; failed reruns remove the old waveform. Generated
files are ignored by Git. `--view` opens the viewer only after tests pass.

Tests cover zeros, signed extremes, cancellation, 100 seeded random cases,
input capture, busy-start rejection, reset cancellation/priority, one-cycle done,
result stability, and successive transactions with continuously asserted start.
These are starter development tests, not formal proof or held-out evaluation.

## Hardware contract

- `N`: vector length, tested at 16, 32 and 64.
- `a` and `b`: packed signed 8-bit elements; element i occupies bits `8*i +: 8`.
- `reset`: synchronous, active high; clears outputs and cancels current work.
- `start`: accepted on a rising clock edge only when idle and not in reset.
- `busy`: high during computation. Starts while busy are ignored.
- `done`: one-cycle pulse at completion.
- `result`: signed 32-bit sum, held until the next completion or reset.
- This baseline completes N cycles after acceptance. The next transaction can
  start at N+1. Clock periods in the testbench are illustrative, not physical
  timing estimates.

## Project Structure

```text
accelerator-design/
├── docs/                               # Documentation, architecture, and project templates
│   ├── architecture.md                 # Four-agent system architecture and workflow diagram
│   └── templates/                      # Conductor specs and Google design doc templates
├── rtl/                                # Verilog / SystemVerilog hardware source
│   └── dot_product.sv                  # Baseline sequential dot-product accelerator
├── scripts/                            # Simulation and evaluation CLI scripts
│   └── simulate.py                     # Icarus compile/run commands and browser viewer launch
├── src/accelerator_design/             # Python package: agent framework and evaluation harness
│   ├── core/                           # Configuration, env loading, OpenAI client, budget tracking
│   │   ├── config.py
│   │   └── llm.py
│   ├── agents/                         # Orchestrator, Designer, Tester, and Benchmarker agents
│   ├── tools/                          # Deterministic runners: simulation, Yosys synthesis, golden ref
│   └── baselines/                      # Comparison arms: single-agent and parameter sweep
├── tests/                              # Test suites
│   ├── tb_dot_product.sv               # Verilog testbench for baseline accelerator
│   └── unit/                           # Python unit tests (e.g. pytest tests/unit)
├── build/                              # Ignored simulation binaries, waveforms (.vcd), and logs
├── pyproject.toml                      # Project metadata and dependencies (uv)
└── Four Agent Accelerator Design Proposal.pdf
```

Icarus runs the simulation; Surfer only displays the resulting waveforms.
No model API calls are involved. Resource counts, synthesis, protected reference
infrastructure, and agent automation remain future work. The existing architecture
proposal names Verilator; this starter deliberately uses Icarus for ease of setup.
Before comparison experiments, choose and freeze one simulator configuration for
all methods. Tested tool versions are recorded in each run's result file.
