#!/usr/bin/env python3
"""Compile, test, and produce a short Surfer-compatible waveform. No pip packages."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
SURFER_URL = "https://app.surfer-project.org/"


def simulate(length):
    output = ROOT / "build" / ("n%d" % length)
    output.mkdir(parents=True, exist_ok=True)
    waveform = output / "waveform.vcd"
    summary = output / "result.json"
    # Never leave stale successful results after a failed rerun.
    waveform.unlink(missing_ok=True)
    summary.unlink(missing_ok=True)
    commands = [
        ["iverilog", "-g2012", "-Wall", "-s", "tb_dot_product",
         "-Ptb_dot_product.N=%d" % length, "-o", str(output / "simulation.vvp"),
         str(ROOT / "rtl/dot_product.sv"), str(ROOT / "tests/tb_dot_product.sv")],
        ["vvp", str(output / "simulation.vvp")],
    ]
    logs = []
    try:
        for command in commands:
            completed = subprocess.run(command, cwd=output, text=True,
                                       capture_output=True, timeout=30)
            logs.append(completed.stdout + completed.stderr)
            print(logs[-1], end="", flush=True)
            completed.check_returncode()
        if not waveform.is_file() or "PASS: N=%d," % length not in logs[-1]:
            raise RuntimeError("Simulation did not produce a passing result and waveform")
    except (subprocess.SubprocessError, RuntimeError) as error:
        waveform.unlink(missing_ok=True)
        summary.write_text(json.dumps({"status": "fail", "length": length,
                                       "error": str(error)}, indent=2) + "\n")
        raise
    finally:
        (output / "simulation.log").write_text("".join(logs))
    version = subprocess.run(["iverilog", "-V"], text=True, capture_output=True,
                             timeout=10).stdout.splitlines()[0]
    summary.write_text(json.dumps({"status": "pass", "length": length,
                                  "simulator": version,
                                  "waveform": str(waveform)}, indent=2) + "\n")
    return waveform


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--length", type=int, choices=(16, 32, 64), default=16)
    parser.add_argument("--all", action="store_true", help="Test lengths 16, 32 and 64")
    parser.add_argument("--view", action="store_true", help="Also open browser-based Surfer")
    args = parser.parse_args()
    if not all(shutil.which(tool) for tool in ("iverilog", "vvp")):
        parser.exit(1, "Icarus is missing. Install it with: brew install icarus-verilog\n")
    try:
        for length in ((16, 32, 64) if args.all else (args.length,)):
            waveform = simulate(length)
            print("Waveform: %s" % waveform)
    except (subprocess.SubprocessError, RuntimeError, OSError) as error:
        parser.exit(1, "Simulation failed: %s\n" % error)
    if args.view:
        webbrowser.open(SURFER_URL)
    print("\nOpen %s and drag waveform.vcd into the viewer." % SURFER_URL)
    print("Expand tb_dot_product > dut and add the signals listed in README.md.")


if __name__ == "__main__":
    main()
