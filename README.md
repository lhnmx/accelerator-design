# Accelerator Design Lab

See the [final-project submission index](final-project/README.md) for the final
evaluation protocol, evidence, red-team report, demonstration and deliverable status.

A local hardware design demo with a recurring four-agent loop, a single-agent
baseline, and a deterministic parameter sweep. Agents choose trusted RTL
architectures; Icarus checks exact arithmetic and protocol behavior, and Yosys
measures generic cells and logic depth. A dashboard shows attempts, the selected
design, and cumulative token/cost accounting.

See [implementation and experiment details](IMPLEMENTATION.md) and the
[implemented architecture and recurring loop](docs/architecture.md), or use the
[dashboard guide](dashboard/README.md) to run a demo. The original waveform demo is retained
below. Cycle counts and logic depth are proxies, not physical timing results.

The [45-run comparison report](docs/experiments/2026-12-01-min-cycles.md) includes
held-out verification, per-run results and estimated API costs. All selected
designs passed, but the four-agent method did not beat the free sweep on median
cycle latency in this sample.
The separate [27-run objective comparison](docs/experiments/2026-12-01-goal-coverage.md)
tests minimum cells, cycles × depth and cycles × cells at N=16. It preserves one
failed single-agent run in the denominator: 26 of 27 selections were valid.
After adding explicit action choices and rejection feedback, a separate
[six-run live validation](docs/experiments/2026-12-01-recovery-validation.md)
passed all held-out selections. It is a compatibility check, not evidence that
the change improves success rates.
The subsequent [six-run action-schema check](docs/experiments/2026-12-01-action-schema-validation.md)
at N=16, 32 and 64 had no rejected actions, but only four feasible held-out
selections. Two runs stopped without meeting constraints. Those outcomes remain
counted and motivated explicit cycle-feasible lane guidance for the agents.
The separate [two-run guidance check](docs/experiments/2026-12-01-cycle-guidance-validation.md)
passed both held-out selections, though models still made some proposals outside
the suggested cycle limits. The controller continues to enforce all constraints.
The latest [indexed-design validation](docs/experiments/2026-12-01-indexed-design-validation.md)
completed six runs without within-run duplicate proposals; five selections were feasible and
passed held-out simulation. Strict Designer replies now select from the current
untested table. This prevents selecting evaluated RTL, but does not guarantee feasibility.

## Setup

On macOS with Homebrew:

```sh
brew install icarus-verilog yosys uv
uv sync
```

This project uses **uv** with Python 3.14, configured in `.python-version` and
`pyproject.toml`. Run `uv sync` on a fresh checkout; `uv run` uses the project
environment automatically, so no manual activation is needed. The simulation
script uses only the Python standard library. Icarus is a separate system tool
installed through Homebrew, not a Python dependency.

## Dashboard demo

```sh
uv run python dashboard/server.py
```

Open `http://127.0.0.1:8080`, choose **Sweep · no API cost**, then click **Run**.
The default six-attempt search displays measured candidates and the selected
Verilog. **Pause** stops at an operation boundary; **Continue** creates a linked
segment with the incumbent, history and cumulative usage; **Stop** is terminal.
Use **Compare methods** to inspect frozen experiment summaries and costs across
methods. Viewing a report makes no model requests.
The **Published summaries** group works immediately after pulling the repository;
**Local evidence** lists experiments generated on that machine. Published summaries
are labeled separately because their raw ignored build artifacts are not included.

To reproduce a local comparison's verified summary from the terminal, use the
directory printed by `compare`:

```sh
uv run accelerator-design report build/TEAM/compare-ID
# Optionally also save to a new file; existing files are never replaced:
uv run accelerator-design report build/TEAM/compare-ID --output build/report-copy.json
```

Reporting makes no model calls or hardware evaluations. It checks the saved
manifest, selections and held-out outcomes before emitting JSON. Partial outcomes
remain labeled partial, and unsuccessful runs remain in the counts and costs.
A zero exit code means the report was verified and produced, not that every run
met its constraints. Corrupt or missing evidence returns an error.

For **4-Agent AI** or **Single Agent**, configure `OPENAI_API_KEY` in the server
environment and enter the model, token/dollar limits and price estimates.
Tokens and dollars are separate limits: money remaining does not guarantee the
next request fits its token reservation. A budget-stopped run can continue with
explicitly increased total limits using the extension checkbox. Prior spending
stays counted, and no API key is sent to the browser.

```sh
uv run pytest tests/unit tests/offline
node --test tests/dashboard/*.test.cjs
uv run pytest tests/integration             # Requires Icarus and Yosys
uv run accelerator-design run --team demo --method sweep --candidates 6
```

The **Validate** GitHub Actions workflow runs the dashboard checks plus all Python
and Icarus/Yosys tests on pushes to `master` and pull requests. It installs the
locked dependencies, uses no API credentials, and requires hardware tests to run
instead of accepting skipped integration checks. The log includes the tool paths
and versions, platform, Python version, test counts and validation summary. Synthesis measurements can
differ across installed Yosys versions; CI checks behavior and repeatability,
not equality with the published macOS experiment measurements.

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
The waveform and sweep demos make no model API calls. The proposal names
Verilator; this implementation uses Icarus for ease of setup. Comparison runs
freeze the tools, constraints, architecture space and inference settings across
methods, then evaluate selected designs against held-out inputs.
