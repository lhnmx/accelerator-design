# Repository Guidelines

## Project Structure & Module Organization

This repository implements an LLM-assisted hardware accelerator design and evaluation pipeline for a signed integer dot-product accelerator, alongside the original `Four Agent Accelerator Design Proposal.pdf`.

- `rtl/` — Baseline Verilog/SystemVerilog hardware (`dot_product.sv`).
- `src/accelerator_design/` — Python package (`core/`, `agents/`, `tools/`, `baselines/`).
  - `baselines/templates.py` — Trusted RTL template generator (`lanes`, `topology`, `pipelined`, `storage_mode`, `adder_type`).
  - `tools/evaluator.py` — Deterministic Icarus Verilog simulation and Yosys synthesis/timing (`ltp -noff`) pipeline.
  - `core/controller.py` — Budget enforcement, attempt accounting, and goal-based selection (`min-latency`, `min-area`, `balanced`, `min-delay`).
  - `agents/methods.py` — Four-agent, single-agent, parameter-sweep, and scripted search methods.
- `dashboard/` — Local web UI (`server.py`) for inspecting live and historical `build/**/run.json` runs.
- `scripts/` — CLI helpers (`simulate.py` for waveform demo, `check.py` for environment sanity checks).
- `tests/` — Verilog testbench (`tb_dot_product.sv`) and Python unit tests (`tests/unit/`).
- `docs/` — Architecture diagrams and design templates.

## Build, Test, and Development Commands

Prerequisites on macOS with Homebrew:

```sh
brew install icarus-verilog yosys uv
uv sync
```

Common commands:

- `uv run pytest tests/unit` — Run Python unit tests.
- `uv run python scripts/check.py --team merge-minds --require-hardware` — Verify Python and hardware toolchain (`iverilog`, `vvp`, `yosys`).
- `uv run python scripts/simulate.py --view` — Run the baseline Verilog simulation and open Surfer.
- `uv run python dashboard/server.py` — Launch the live dashboard at `http://127.0.0.1:8080`.
- `uv run accelerator-design run --team merge-minds --method sweep --length 16 --candidates 4` — Run a parameter sweep.

## Coding Style & Naming Conventions

Python code targets Python 3.14 (managed via `uv` and `pyproject.toml`). Keep controller and evaluator changes deterministic and well-tested. Avoid modifying `rtl/dot_product.sv` or the default baseline template string without updating expected hashes and tests.

## Testing Guidelines

Run `uv run pytest tests/unit` after Python changes. When modifying `templates.py` or `evaluator.py`, validate generated RTL with `iverilog` and `yosys` to ensure zero warnings, exact arithmetic, and valid netlists.

## Commit & Pull Request Guidelines

Use concise, imperative commit subjects such as `feat: add shift-register storage mode and timing metric`. Pull requests should explain the change, its purpose, and validation performed.
