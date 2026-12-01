#!/usr/bin/env python3
"""Run offline/unit/hardware tests and save an explicit validation summary."""
import argparse
import json
import platform
from pathlib import Path
import shutil
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from accelerator_design.tools.process import ToolError, ToolRunner


class CountingResult(unittest.TextTestResult):
    """Count successful test methods correctly when subtests fail."""
    passed = 0

    def addSuccess(self, test):
        super().addSuccess(test)
        self.passed += 1


def suite_summary(result):
    return {"run": result.testsRun, "failures": len(result.failures),
            "errors": len(result.errors), "skipped": len(result.skipped),
            "passed": result.passed}


def hardware_validated(result):
    return result.wasSuccessful() and not result.skipped and result.passed > 0


def tool_versions(executables, output):
    """Keep bounded version probes and diagnostics alongside the validation."""
    output.mkdir(parents=True, exist_ok=True)
    runner = ToolRunner(seconds=15, max_calls=3)
    versions = {}
    for name, executable in executables.items():
        if executable is None:
            versions[name] = {"status": "missing", "version": None}
            continue
        try:
            text = runner.run([executable, "-V"], output, 5, "version_" + name,
                              max_log_bytes=65536)
            lines = text.strip().splitlines()
            versions[name] = {"status": "reported" if lines else "unavailable",
                              "version": lines[0] if lines else None}
        except ToolError as error:
            versions[name] = {"status": error.status, "version": None}
    return versions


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
        print(name + ":", flush=True)
        result = unittest.TextTestRunner(stream=sys.stdout, verbosity=2,
                                         resultclass=CountingResult).run(suite)
        results[name] = suite_summary(result)
        success = success and result.wasSuccessful()
    hardware = hardware_validated(result)
    output = ROOT / "build" / args.team / "validation.json"
    executables = {name: shutil.which(name) for name in ("iverilog", "vvp", "yosys")}
    report = {"python": platform.python_version(), "suites": results,
              "platform": {"system": platform.system(), "machine": platform.machine()},
              "hardware_validated": hardware,
              "tools": executables,
              "tool_versions": tool_versions(executables, output.parent / "tool-versions"),
              "status": "pass" if success and hardware else "offline_only" if success else "fail",
              "live_model_calls": 0}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    print("Validation:", output)
    return 0 if success and (hardware or not args.require_hardware) else 1


if __name__ == "__main__":
    raise SystemExit(main())
