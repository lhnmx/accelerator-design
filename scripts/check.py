#!/usr/bin/env python3
"""Run offline/unit/hardware tests and save an explicit validation summary."""
import argparse
import io
import json
import platform
from pathlib import Path
import shutil
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--team", required=True)
    parser.add_argument("--require-hardware", action="store_true",
                        help="Return failure if real hardware tests cannot run")
    args = parser.parse_args()
    if not args.team or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in args.team):
        parser.error("Invalid team name")
    results = {}
    success = True
    for name in ("unit", "offline", "integration"):
        suite = unittest.TestLoader().discover(str(ROOT / "tests" / name))
        stream = io.StringIO()
        result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
        print(name + ":\n" + stream.getvalue())
        results[name] = {"run": result.testsRun, "failures": len(result.failures),
                         "errors": len(result.errors), "skipped": len(result.skipped),
                         "passed": result.testsRun-len(result.failures)-len(result.errors)-len(result.skipped)}
        success = success and result.wasSuccessful()
    hardware = results["integration"]["skipped"] == 0 and results["integration"]["passed"] > 0
    report = {"python": platform.python_version(), "suites": results,
              "hardware_validated": hardware,
              "tools": {name: shutil.which(name) for name in ("iverilog", "vvp", "yosys")},
              "status": "pass" if success and hardware else "offline_only" if success else "fail",
              "live_model_calls": 0}
    output = ROOT / "build" / args.team / "validation.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    print("Validation:", output)
    return 0 if success and (hardware or not args.require_hardware) else 1


if __name__ == "__main__":
    raise SystemExit(main())
