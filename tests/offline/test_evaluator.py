"""Exercise the actual evaluator with controlled external-tool outputs."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from accelerator_design.baselines.templates import render
from accelerator_design.tools.evaluator import EvaluationConfig, Evaluator
from accelerator_design.tools.process import ToolError


class Runner:
    def __init__(self):
        self.calls = []
        self.failure = None
        self.marker = "EVAL_PASS latency=8 interval=9 cases=9\n"
        self.kind = "$_AND_"
        self.compile_output = ""
        self.limits = {}

    def run(self, command, cwd, timeout, label, **limits):
        self.calls.append(label)
        self.limits[label] = {"timeout": timeout, **limits}
        if self.failure == label:
            raise ToolError(label+"_failed", "injected failure")
        if label.startswith("version_"):
            return label+" fixed-test-version"
        if label == "compile":
            return self.compile_output
        if label == "simulate":
            return self.marker
        if label == "synthesize":
            (Path(cwd)/"netlist.json").write_text(json.dumps({
                "modules": {"dot_product": {"cells": {"g": {"type": self.kind}}}}}))
        return ""


class EvaluatorTests(unittest.TestCase):
    def evaluate(self, root, runner, config=None, source=None, supplemental=None):
        with patch("accelerator_design.tools.evaluator.shutil.which", return_value="/fake/tool"):
            evaluator = Evaluator(root, config or EvaluationConfig(random_cases=1), runner)
            return evaluator.evaluate(source or render(2), supplemental)

    def test_faster_correct_candidate_measured_and_bound_to_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = Runner()
            result = self.evaluate(tmp, runner)
            self.assertEqual(result["status"], "pass")
            self.assertEqual(result["latency"], 8)
            self.assertEqual(result["resources"], 1)
            self.assertEqual(runner.calls[-3:], ["compile", "simulate", "synthesize"])
            saved = json.loads((Path(result["artifacts"])/"result.json").read_text())
            self.assertEqual(saved, result)
            self.assertEqual(len(result["config_hash"]), 64)

    def test_no_synthesis_after_failed_simulation(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = Runner()
            runner.failure = "simulate"
            result = self.evaluate(tmp, runner)
            self.assertEqual(result["status"], "simulate_failed")
            self.assertNotIn("synthesize", runner.calls)
            self.assertIsNone(result["resources"])

    def test_compile_warnings_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = Runner()
            runner.compile_output = "warning: width mismatch"
            result = self.evaluate(tmp, runner)
            self.assertEqual(result["status"], "lint_failed")
            self.assertNotIn("simulate", runner.calls)

    def test_missing_marker_and_invalid_interval_rejected(self):
        for marker in ("", "EVAL_PASS latency=8 interval=8 cases=9\n",
                       "EVAL_PASS latency=0 interval=1 cases=9\n",
                       "EVAL_PASS latency=8 interval=9 cases=8\n"):
            with self.subTest(marker=marker), tempfile.TemporaryDirectory() as tmp:
                runner = Runner()
                runner.marker = marker
                self.assertEqual(self.evaluate(tmp, runner)["status"], "simulate_failed")

    def test_unmapped_synthesis_not_eligible(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = Runner()
            runner.kind = "$mul"
            result = self.evaluate(tmp, runner)
            self.assertNotEqual(result["status"], "pass")
            self.assertIsNone(result["resources"])

    def test_configuration_change_changes_evidence_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = self.evaluate(tmp, Runner())
            second = self.evaluate(tmp, Runner(), EvaluationConfig(seed=42, random_cases=1))
            self.assertNotEqual(first["config_hash"], second["config_hash"])
            self.assertNotEqual(first["suite_hash"], second["suite_hash"])

    def test_prohibited_source_never_invokes_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = Runner()
            result = self.evaluate(tmp, runner, source=render(2)+"\ninitial $finish;")
            self.assertEqual(runner.calls, [])
            self.assertNotEqual(result["status"], "pass")

    def test_synthesis_uses_separate_limit_and_all_limits_bind_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = Runner()
            first = self.evaluate(tmp, runner)
            self.assertEqual(runner.limits["simulate"]["timeout"], 60)
            self.assertEqual(runner.limits["synthesize"]["timeout"], 300)
            self.assertEqual(runner.limits["synthesize"]["max_artifact_bytes"], 128*1024*1024)
            for change in ({"synthesis_timeout": 301}, {"max_log_bytes": 1024},
                           {"max_artifact_bytes": 64*1024*1024}, {"synthesis_flow": "standard"}):
                with self.subTest(change=change):
                    second = self.evaluate(tmp, Runner(), EvaluationConfig(random_cases=1, **change))
                    self.assertNotEqual(first["config_hash"], second["config_hash"])

    def test_invalid_output_and_synthesis_limits_are_rejected(self):
        for change in ({"synthesis_timeout": 0}, {"synthesis_timeout": float("nan")},
                       {"max_log_bytes": 0}, {"max_artifact_bytes": -1},
                       {"max_artifact_bytes": True}, {"synthesis_flow": "unknown"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                EvaluationConfig(**change)


if __name__ == "__main__":
    unittest.main()
