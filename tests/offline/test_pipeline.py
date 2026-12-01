"""Offline behavioral tests; no SDK, model requests, or hardware tools required."""
from __future__ import annotations

import json
import contextlib
import io
import os
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from accelerator_design.agents.methods import AgentMethod, SweepMethod
from accelerator_design.baselines.templates import legal_lanes, render
from accelerator_design.cli import main
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.llm import BudgetExceededError, BudgetTracker, LLMService
from accelerator_design.core.records import CandidateStore, digest, write_json
from accelerator_design.experiments import freeze_manifest, heldout, summarize, verify_run
from accelerator_design.tools.evaluator import EvaluationConfig, Evaluator, resource_counts, validate_source
from accelerator_design.tools.process import ToolError, ToolRunner
from accelerator_design.tools.reference import dot, packed, suite, testbench, validate_cases


class BudgetTests(unittest.TestCase):
    def service(self, tracker, usage, text="valid result"):
        client = MagicMock()
        client.chat.completions.create.return_value = NS(
            usage=usage, choices=[NS(message=NS(content=text), finish_reason="stop")])
        return LLMService(tracker, "test", client_factory=lambda: client), client

    def test_reject_before_request(self):
        tracker = BudgetTracker(100, 1, (1, 1))
        service, client = self.service(tracker, None)
        with self.assertRaises(BudgetExceededError):
            service.complete("designer", [{"role": "user", "content": "hello"}], max_completion_tokens=10)
        client.chat.completions.create.assert_not_called()

    def test_exact_limit_preserves_response(self):
        # Prompt bound: 256 + len("x") + 256 = 513.
        tracker = BudgetTracker(523, 1, (1, 1))
        service, client = self.service(tracker, NS(prompt_tokens=513, completion_tokens=10))
        reply = service.complete("designer", [{"role": "user", "content": "x"}], max_completion_tokens=10)
        self.assertEqual(reply.content, "valid result")
        self.assertEqual(tracker.total_tokens, 523)
        with self.assertRaises(BudgetExceededError):
            service.complete("designer", [{"role": "user", "content": "x"}], max_completion_tokens=10)
        self.assertEqual(client.chat.completions.create.call_count, 1)

    def test_unknown_usage_retains_reservation_and_stops(self):
        tracker = BudgetTracker(10000, 1, (1, 1))
        service, client = self.service(tracker, None)
        self.assertEqual(service.complete("tester", [{"role": "user", "content": "x"}],
                                          max_completion_tokens=10).content, "valid result")
        self.assertEqual(tracker.total_tokens, 523)
        self.assertFalse(tracker.records[0].usage_known)
        with self.assertRaises(BudgetExceededError):
            tracker.check_budget()

    def test_failure_is_charged_no_implicit_retry(self):
        tracker = BudgetTracker(10000, 1, (1, 1))
        service, client = self.service(tracker, None)
        client.chat.completions.create.side_effect = TimeoutError("offline injected timeout")
        with self.assertRaises(TimeoutError):
            service.complete("orchestrator", [{"role": "user", "content": "x"}], max_completion_tokens=10)
        self.assertEqual(client.chat.completions.create.call_count, 1)
        self.assertEqual(tracker.total_tokens, 523)
        self.assertTrue(tracker.blocked)

    def test_dollar_reservation(self):
        tracker = BudgetTracker(100000, 0.000001, (10, 10))
        with self.assertRaises(BudgetExceededError):
            tracker.reserve("designer", "test", 100, 100)
        self.assertEqual(tracker.records, [])

    def test_unknown_pricing_rejected(self):
        with self.assertRaises(ValueError):
            BudgetTracker().reserve("designer", "unpriced-model", 1, 1)

    def test_reported_overrun_preserves_response_blocks_next(self):
        tracker = BudgetTracker(10000, 1, (1, 1))
        service, _ = self.service(tracker, NS(prompt_tokens=1000, completion_tokens=10))
        reply = service.complete("designer", [{"role": "user", "content": "x"}], max_completion_tokens=10)
        self.assertEqual(reply.usage.total_tokens, 1010)
        self.assertTrue(tracker.blocked)

    def test_no_shared_default_tracker(self):
        self.assertIsNot(LLMService(model="gpt-4o").tracker, LLMService(model="gpt-4o").tracker)

    def test_reconcile_once(self):
        tracker = BudgetTracker(10000, 1, (1, 1))
        reservation = tracker.reserve("tester", "test", 100, 100)
        tracker.reconcile(reservation, 50, 50)
        with self.assertRaises(ValueError):
            tracker.reconcile(reservation, 0, 0)


class ReferenceTests(unittest.TestCase):
    def test_extremes_and_packing(self):
        self.assertEqual(dot([-128]*64, [-128]*64), 1048576)
        self.assertEqual(dot([-128]*64, [127]*64), -1040384)
        self.assertEqual(packed([-1, -128, 1]), 0x0180ff)

    def test_declarative_inputs_only(self):
        bad = [{"a": [True]*16, "b": [0]*16},
               {"a": [128]*16, "b": [0]*16},
               {"a": [0]*15, "b": [0]*16},
               {"a": [0]*16, "b": [0]*16, "expected": 123}]
        for case in bad:
            with self.subTest(case=case), self.assertRaises(ValueError):
                validate_cases([case], 16)

    def test_reproducible_suite_and_latency_independent_harness(self):
        cases = suite(16, 7, 100)
        self.assertEqual(cases, suite(16, 7, 100))
        self.assertNotEqual(cases, suite(16, 8, 100))
        harness = testbench(16, cases, 256)
        self.assertIn("cycles != latency", harness)
        self.assertNotIn("cycles != N", harness)
        self.assertIn("Reset cancellation", harness)

    def test_template_and_source_policy(self):
        for lanes in legal_lanes(64):
            validate_source(render(lanes))
        for source in [render(1) + '\ninitial $finish;',
                       render(1).replace("module dot_product", '`ifdef SYNTHESIS\nmodule dot_product'),
                       render(1) + '\n// synthesis translate_off',
                       render(1).replace("posedge clk", "posedge start")]:
            with self.assertRaises(ValueError):
                validate_source(source)

    def test_resource_counts_reject_unmapped_latches_blackboxes(self):
        def net(kind):
            return {"modules": {"dot_product": {"cells": {"cell": {"type": kind}}}}}
        self.assertEqual(resource_counts(net("$_AND_")), {"$_AND_": 1})
        self.assertEqual(resource_counts(net("$_SDFFE_PP0P_")), {"$_SDFFE_PP0P_": 1})
        for kind in ("$mul", "$_DLATCH_P_", "unknown_module"):
            with self.assertRaises(ValueError):
                resource_counts(net(kind))

    def test_candidate_identity_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = CandidateStore(tmp)
            identity = store.create(render(1))
            self.assertEqual(store.create(render(1)), identity)
            path = Path(tmp) / (identity+".sv")
            path.chmod(0o644)
            path.write_text("changed")
            with self.assertRaises(ValueError):
                store.read(identity)
            with self.assertRaises(ValueError):
                store.read("../escape")


class FakeEvaluator:
    """Only a controller test double. Never used by the CLI or reported as hardware."""
    def __init__(self, root=None, config=None, runner=None):
        self.config = config or EvaluationConfig()
        self.config_hash = digest({"fake": True, "length": self.config.length})
        self.calls = 0
        self.behavior = {}

    def evaluate(self, source, supplemental=None, synthesize=True):
        import re
        self.calls += 1
        lanes = int(re.search(r"LANES = (\d+)", source)[1])
        result = {"candidate_hash": digest(source), "config_hash": self.config_hash,
                  "supplemental_hash": digest(supplemental or []), "status": "pass",
                  "latency": self.config.length//lanes, "interval": self.config.length//lanes+1,
                  "resources": 100*lanes, "cell_types": {"FAKE_TEST_CELL": 100*lanes}}
        result.update(self.behavior.get(lanes, {}))
        return result


class SequenceMethod:
    def __init__(self, lanes, actions=None):
        self.lanes = iter(lanes)
        self.actions = iter(actions) if actions else None
        self.decisions = []
        self.parents = []

    def action(self, state):
        if self.actions:
            action = next(self.actions)
            if action == "repair":
                return {"action": action, "parent": state["recent_attempts"][-1]["candidate_hash"]}
            if action == "stop":
                return {"action": "stop"}
        return {"action": "explore", "parent": state["best_hash"]}

    def proposal(self, state):
        self.parents.append(state["parent_hash"])
        return {"lanes": next(self.lanes), "hypothesis": "offline"}

    def tests(self, state):
        return {"cases": []}

    def interpret(self, state):
        return {"interpretation": "offline"}

    def diagnose(self, state):
        return {"diagnosis": "offline evaluation failure", "recommendation": "try another lane count"}


class ControllerTests(unittest.TestCase):
    def run_case(self, directory, lanes, limit=None, evaluator=None, actions=None):
        evaluator = evaluator or FakeEvaluator()
        method = SequenceMethod(lanes, actions)
        controller = Controller(Path(directory)/"run", evaluator, method,
                                RunConfig("test", length=16, alpha=4, candidate_limit=limit or len(lanes)))
        return controller.run(), evaluator, method

    def test_select_fastest_feasible_and_keep_tie(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _, _ = self.run_case(tmp, [2, 4, 8, 4])
            self.assertEqual(run["selected"]["latency"], 4)
            self.assertEqual([a["selected"] for a in run["attempts"]], [True, True, False, False])
            self.assertEqual(run["resource_cap"], 400)
            verify_run(run)

    def test_duplicates_consume_attempts_but_cache_measurements(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, evaluator, _ = self.run_case(tmp, [2, 2, 2])
            self.assertEqual(len(run["attempts"]), 3)
            self.assertEqual(evaluator.calls, 2)  # baseline plus first candidate
            self.assertTrue(run["attempts"][-1]["result"]["cached"])

    def test_repair_uses_failed_parent_keeps_incumbent(self):
        with tempfile.TemporaryDirectory() as tmp:
            evaluator = FakeEvaluator()
            evaluator.behavior[4] = {"status": "simulate_failed"}
            run, _, method = self.run_case(tmp, [2, 4, 1], evaluator=evaluator,
                                          actions=["explore", "explore", "repair"])
            self.assertEqual(run["selected"]["latency"], 8)
            self.assertEqual(method.parents[-1], digest(render(4)))

    def test_stale_evidence_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            evaluator = FakeEvaluator()
            evaluator.behavior[2] = {"candidate_hash": "0"*64}
            run, _, _ = self.run_case(tmp, [2], evaluator=evaluator)
            self.assertEqual(run["selected"]["latency"], 16)
            self.assertFalse(run["attempts"][0]["feasible"])

    def test_invalid_baseline_reports_setup_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            evaluator = FakeEvaluator()
            evaluator.behavior[1] = {"status": "infrastructure_error"}
            run, _, _ = self.run_case(tmp, [2], evaluator=evaluator)
            self.assertEqual(run["status"], "setup_failed")
            self.assertIsNone(run["selected"])
            self.assertEqual(run["attempts"], [])

    def test_malformed_proposals_consume_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _, _ = self.run_case(tmp, [True, 3, 0])
            self.assertEqual(len(run["attempts"]), 3)
            self.assertEqual(run["selected"]["latency"], 16)

    def test_stop_does_not_consume_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, _, _ = self.run_case(tmp, [2], actions=["stop"])
            self.assertEqual(run["termination_reason"], "explicit_stop")
            self.assertEqual(run["attempts"], [])

    def test_interpretation_failure_preserves_verified_improvement(self):
        with tempfile.TemporaryDirectory() as tmp:
            method = SequenceMethod([2])
            method.interpret = MagicMock(side_effect=BudgetExceededError("budget"))
            controller = Controller(Path(tmp)/"run", FakeEvaluator(), method,
                                    RunConfig("test", candidate_limit=1))
            run = controller.run()
            self.assertEqual(run["selected"]["latency"], 8)
            self.assertEqual(run["status"], "budget_stopped")
            verify_run(run)

    def test_invalid_actions_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            method = SequenceMethod([])
            method.action = MagicMock(return_value={"action": "repair", "parent": "unknown"})
            controller = Controller(Path(tmp)/"run", FakeEvaluator(), method, RunConfig("test"))
            run = controller.run()
            self.assertEqual(run["termination_reason"], "invalid_action_limit")
            self.assertEqual(method.action.call_count, 3)


class AgentTests(unittest.TestCase):
    def test_four_agent_loop_with_mocked_transport(self):
        baseline = digest(render(1))
        replies = [
            {"action": "explore", "parent": baseline, "reason": "try two lanes"},
            {"lanes": 2, "hypothesis": "halve cycle latency"},
            {"cases": [], "diagnosis": "fixed suite covers the contract"},
            {"interpretation": "verified faster result"},
            {"action": "stop", "reason": "finished"},
        ]
        client = MagicMock()
        client.chat.completions.create.side_effect = [
            NS(usage=NS(prompt_tokens=50, completion_tokens=10),
               choices=[NS(message=NS(content=json.dumps(reply)), finish_reason="stop")])
            for reply in replies]
        tracker = BudgetTracker(100000, 1, (1, 1))
        service = LLMService(tracker, "offline-test", client_factory=lambda: client)
        method = AgentMethod(service, 16)
        with tempfile.TemporaryDirectory() as tmp:
            controller = Controller(Path(tmp)/"run", FakeEvaluator(), method,
                                    RunConfig("test", method="four-agent", candidate_limit=2, min_candidates=1, target_latency=8), tracker)
            run = controller.run()
            self.assertEqual(run["status"], "completed")
            self.assertEqual(run["termination_reason"], "target_achieved")
            self.assertEqual(run["selected"]["latency"], 8)
            self.assertEqual(tracker.total_tokens, 240)
            self.assertEqual(set(method.contexts), {"orchestrator", "designer", "tester", "benchmarker"})
            self.assertEqual(client.chat.completions.create.call_count, 4)
            verify_run(run)

    def test_context_isolation_and_single_agent_sharing(self):
        service = MagicMock()
        service.complete.return_value = NS(content='{"interpretation":"ok"}', finish_reason="stop")
        four = AgentMethod(service, 16)
        four.ask("designer", "one", {})
        four.ask("tester", "two", {})
        self.assertEqual(len(service.complete.call_args.args[1]), 2)
        self.assertEqual(set(four.contexts), {"designer", "tester"})
        single = AgentMethod(service, 16, single=True)
        single.ask("designer", "one", {})
        single.ask("tester", "two", {})
        self.assertEqual(len(service.complete.call_args.args[1]), 4)
        self.assertEqual(set(single.contexts), {"single"})

    def test_supplemental_expected_answer_rejected(self):
        service = MagicMock()
        service.complete.return_value = NS(content=json.dumps({
            "cases": [{"a": [0]*16, "b": [0]*16, "expected": 1}], "diagnosis": "fake"}),
            finish_reason="stop")
        with self.assertRaises(ValueError):
            AgentMethod(service, 16).tests({})

    def test_scripted_runs_not_model_comparisons(self):
        method = SweepMethod(16, 1)
        self.assertEqual({p["lanes"] for p in method.order}, {1, 2, 4, 8, 16})
        self.assertTrue(any(p["pipelined"] for p in method.order))
        self.assertEqual(len({digest(render(**p)) for p in method.order}), len(method.order))


class ProcessTests(unittest.TestCase):
    def test_process_timeout_and_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = ToolRunner(seconds=10, max_calls=1)
            with self.assertRaises(ToolError) as error:
                runner.run([sys.executable, "-c", "import time; time.sleep(5)"], tmp, 0.1, "sleep")
            self.assertEqual(error.exception.status, "tool_timeout")
            with self.assertRaises(ToolError) as error:
                runner.run([sys.executable, "-c", "pass"], tmp, 1, "second")
            self.assertEqual(error.exception.status, "tool_budget")

    def test_credentials_not_in_child_environment(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"OPENAI_API_KEY": "test-secret"}):
            output = ToolRunner().run([sys.executable, "-c",
                                      "import os; print('OPENAI_API_KEY' in os.environ)"], tmp, 5, "env")
            self.assertEqual(output.strip(), "False")

    def test_missing_tools_produce_explicit_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            evaluator = Evaluator(tmp, EvaluationConfig(iverilog="nonexistent-evaluator-tool"))
            result = evaluator.evaluate(render(1))
            self.assertEqual(result["status"], "infrastructure_error")
            self.assertIsNone(result["resources"])


class ExperimentTests(unittest.TestCase):
    def create_run(self, root, name, method="sweep", fail=False):
        evaluator = FakeEvaluator()
        if fail:
            evaluator.behavior[1] = {"status": "simulate_failed"}
        controller = Controller(root/name, evaluator, SequenceMethod([2]),
                                RunConfig("test", method=method, candidate_limit=1))
        controller.run()
        return root/name/"run.json"

    def test_report_enforces_explicit_constraints_and_delay_evidence(self):
        for constraint in ({'target_area': 50}, {'target_latency': 1}, {'goal': 'min-delay'}):
            with self.subTest(constraint=constraint), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                controller = Controller(root/'run', FakeEvaluator(), SequenceMethod([2]),
                    RunConfig('test', candidate_limit=1, **constraint))
                controller.run()
                manifest = freeze_manifest(root, [root/'run/run.json'], [{'method': 'sweep', 'length': 16}])
                outcomes = heldout(manifest, EvaluationConfig(), 9, FakeEvaluator)
                row = summarize(manifest, outcomes)['rows'][0]
                self.assertEqual(row['scheduled'], 1)
                self.assertEqual(row['heldout_valid'], 0)
                self.assertIsNone(row['objective'])

    def test_report_objective_matches_area_goal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = Controller(root/'run', FakeEvaluator(), SequenceMethod([2]),
                RunConfig('test', candidate_limit=1, goal='min-area'))
            controller.run()
            manifest = freeze_manifest(root, [root/'run/run.json'], [{'method': 'sweep', 'length': 16}])
            outcomes = heldout(manifest, EvaluationConfig(), 9, FakeEvaluator)
            row = summarize(manifest, outcomes)['rows'][0]
            self.assertEqual(row['goal'], 'min-area')
            self.assertEqual(row['objective']['median'], 100)
            self.assertEqual(row['objective_improvement_percent']['median'], 0)

    def test_mismatched_search_contract_cannot_freeze(self):
        for field, value in [('goal', 'min-area'), ('target_latency', 4), ('candidate_limit', 2),
                             ('min_candidates', 2), ('space_hash', 'different')]:
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                paths = [self.create_run(root, 'one'), self.create_run(root, 'two')]
                run = json.loads(paths[1].read_text())
                run['search_space' if field == 'space_hash' else 'config'][field] = value
                run.pop('selection_digest')
                run['selection_digest'] = digest(run)
                write_json(paths[1], run)
                with self.assertRaisesRegex(ValueError, 'must match'):
                    freeze_manifest(root, paths, [{'method': 'sweep', 'length': 16}]*2)

    def test_freeze_before_holdout_and_full_denominator(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = [self.create_run(root, "first"), self.create_run(root, "failed", fail=True)]
            manifest = freeze_manifest(root, paths, [{"method": "sweep", "length": 16}]*2)
            outcomes = heldout(manifest, EvaluationConfig(), 9, FakeEvaluator)
            summary = summarize(manifest, outcomes)
            self.assertEqual(summary["rows"][0]["scheduled"], 2)
            self.assertEqual(summary["rows"][0]["heldout_valid"], 1)
            with self.assertRaises(ValueError):
                heldout(manifest, EvaluationConfig(), 10, FakeEvaluator)

    def test_mixed_synthesis_evidence_cannot_freeze(self):
        for field, values in (("synthesis_flow_hash", ("flow-a", "flow-b")),
                              ("evaluation_settings", ({"synthesis_timeout": 60},
                                                       {"synthesis_timeout": 300}))):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                paths = [self.create_run(root, "first"), self.create_run(root, "second")]
                for path, value in zip(paths, values):
                    run = json.loads(path.read_text())
                    run["baseline"][field] = value
                    run.pop("selection_digest")
                    run["selection_digest"] = digest(run)
                    write_json(path, run)
                with self.assertRaisesRegex(ValueError, "evaluation settings"):
                    freeze_manifest(root, paths, [{"method": "sweep", "length": 16}]*2)

    def test_changed_selection_blocks_all_holdout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = self.create_run(root, "first")
            manifest = freeze_manifest(root, [path], [{"method": "sweep", "length": 16}])
            run = json.loads(path.read_text())
            run["selected"]["latency"] = 1
            write_json(path, run)
            with self.assertRaises(ValueError):
                heldout(manifest, EvaluationConfig(), 9, FakeEvaluator)
            self.assertFalse((root/"heldout.json").exists())

    def test_live_requires_explicit_authorization(self):
        with patch("accelerator_design.cli.execute_run") as execute:
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                main(["run", "--team", "test", "--method", "four-agent"])
            execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
