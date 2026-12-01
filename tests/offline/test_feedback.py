"""Regression coverage for repair routing, diagnosis, and terminal statuses."""
import contextlib
import io
import json
import tempfile
import unittest
from itertools import product
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

from accelerator_design.agents.methods import AgentMethod, SweepMethod
from accelerator_design.baselines.templates import render
from accelerator_design.cli import main
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.llm import BudgetExceededError, BudgetTracker, LLMService
from accelerator_design.core.records import digest
from accelerator_design.experiments import verify_run
from test_pipeline import FakeEvaluator, SequenceMethod


class FeedbackTests(unittest.TestCase):
    def test_over_cap_parent_can_be_repaired_without_selecting_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            method = SequenceMethod([8, 2], ["explore", "repair"])
            proposal = method.proposal
            method.proposal = MagicMock(side_effect=proposal)
            method.diagnose = MagicMock(return_value={
                "diagnosis": "800 cells exceeds 400", "recommendation": "reduce lanes"})
            controller = Controller(Path(tmp)/"run", FakeEvaluator(), method,
                                    RunConfig("test", candidate_limit=2))
            run = controller.run()
            first, second = run["attempts"]
            self.assertFalse(first["selected"])
            self.assertTrue(first["repairable"])
            self.assertEqual(first["result"]["status"], "pass")
            self.assertEqual(first["feedback"]["kind"], "resource_cap_exceeded")
            self.assertEqual(first["feedback"]["excess_resources"], 400)
            self.assertEqual(second["parent_hash"], digest(render(8)))
            repair_context = method.proposal.call_args_list[1].args[0]
            self.assertEqual(repair_context["parent_source"], render(8))
            self.assertEqual(repair_context["feedback"], first["feedback"])
            self.assertEqual(run["selected"]["latency"], 8)
            self.assertEqual(run["status"], "completed")
            method.diagnose.assert_called_once()
            verify_run(run)

    def test_feasible_parent_cannot_be_repaired(self):
        with tempfile.TemporaryDirectory() as tmp:
            method = SequenceMethod([2], ["explore", "repair", "repair", "repair"])
            run = Controller(Path(tmp)/"run", FakeEvaluator(), method,
                             RunConfig("test", candidate_limit=2)).run()
            self.assertEqual(run["status"], "run_failed")
            self.assertEqual(run["termination_reason"], "invalid_action_limit")
            self.assertEqual(len(run["attempts"]), 1)
            self.assertFalse(run["attempts"][0]["repairable"])
            self.assertEqual(run["selected"]["latency"], 8)
            verify_run(run)

    def test_tool_failures_and_budget_exhaustion_have_distinct_statuses(self):
        failures = (("infrastructure_error", "infrastructure_failed"),
                                 ("artifact_limit", "infrastructure_failed"),
                                 ("log_limit", "infrastructure_failed"),
                                 ("wall_timeout", "budget_stopped"),
                                 ("tool_budget", "budget_stopped"))
        for goal, (status, expected) in product(
                ("min-latency", "min-area", "min-delay", "balanced"), failures):
            with self.subTest(goal=goal, status=status), tempfile.TemporaryDirectory() as tmp:
                evaluator = FakeEvaluator()
                evaluator.behavior[1] = {"effective_delay": 100}
                evaluator.behavior[2] = {"status": status, "error": "injected",
                                         "latency": None, "resources": None}
                method = SequenceMethod([2, 4])
                method.diagnose = MagicMock(return_value={"diagnosis": "failure", "recommendation": "repair"})
                method.interpret = MagicMock(return_value={"interpretation": "checked"})
                run = Controller(Path(tmp)/"run", evaluator, method,
                                 RunConfig("test", goal=goal, target_latency=16, candidate_limit=2)).run()
                self.assertEqual(run["status"], expected)
                self.assertEqual(run["termination_reason"], status)
                self.assertEqual(run["selected"]["latency"], 16)
                self.assertFalse(run["attempts"][0]["repairable"])
                self.assertEqual(len(run["attempts"]), 1)
                self.assertNotIn("error", run["attempts"][0])
                method.diagnose.assert_not_called()
                method.interpret.assert_not_called()
                verify_run(run)

    def test_missing_measurements_allow_design_failure_diagnosis_and_repair(self):
        for goal in ("min-latency", "min-area", "min-delay", "balanced"):
            with self.subTest(goal=goal), tempfile.TemporaryDirectory() as tmp:
                evaluator = FakeEvaluator()
                evaluator.behavior[1] = {"effective_delay": 100}
                evaluator.behavior[8] = {"status": "simulate_failed", "latency": None,
                                         "resources": None, "error": "incorrect result"}
                evaluator.behavior[2] = {"effective_delay": 50}
                method = SequenceMethod([8, 2], ["explore", "repair"])
                method.diagnose = MagicMock(return_value={"diagnosis": "wrong output", "recommendation": "repair"})
                method.interpret = MagicMock(return_value={"interpretation": "checked"})
                run = Controller(Path(tmp)/"run", evaluator, method,
                                 RunConfig("test", goal=goal, target_latency=16, candidate_limit=2)).run()
                self.assertEqual(run["status"], "completed")
                self.assertEqual(len(run["attempts"]), 2)
                self.assertTrue(run["attempts"][0]["repairable"])
                self.assertNotIn("error", run["attempts"][0])
                self.assertEqual(run["attempts"][1]["parent_hash"], digest(render(8)))
                method.diagnose.assert_called_once()
                method.interpret.assert_called_once()
                verify_run(run)

    def test_invalid_evidence_stops_without_model_diagnosis(self):
        invalid = ({"candidate_hash": "0"*64}, {"resources": None}, {"latency": None})
        for goal, evidence in product(("min-latency", "min-area", "min-delay", "balanced"), invalid):
            with self.subTest(goal=goal, evidence=evidence), tempfile.TemporaryDirectory() as tmp:
                evaluator = FakeEvaluator()
                evaluator.behavior[1] = {"effective_delay": 100}
                evaluator.behavior[8] = evidence
                method = SequenceMethod([8, 2])
                method.diagnose = MagicMock(return_value={"diagnosis": "failure", "recommendation": "repair"})
                method.interpret = MagicMock(return_value={"interpretation": "checked"})
                run = Controller(Path(tmp)/"run", evaluator, method,
                                 RunConfig("test", goal=goal, candidate_limit=2)).run()
                self.assertEqual(run["status"], "infrastructure_failed")
                self.assertEqual(run["termination_reason"], "invalid_evaluation_evidence")
                self.assertEqual(len(run["attempts"]), 1)
                self.assertFalse(run["attempts"][0]["repairable"])
                self.assertNotIn("error", run["attempts"][0])
                method.diagnose.assert_not_called()
                method.interpret.assert_not_called()
                verify_run(run)

    def test_malformed_diagnosis_preserves_failure_and_allows_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            evaluator = FakeEvaluator()
            evaluator.behavior[8] = {"status": "simulate_failed", "error": "incorrect result"}
            method = SequenceMethod([8, 2], ["explore", "repair"])
            method.diagnose = MagicMock(return_value={"diagnosis": 123})
            run = Controller(Path(tmp)/"run", evaluator, method,
                             RunConfig("test", candidate_limit=2)).run()
            self.assertEqual(run["status"], "completed")
            self.assertEqual(run["selected"]["latency"], 8)
            first = run["attempts"][0]
            self.assertIn("diagnosis_error", first)
            self.assertEqual(first["feedback"]["evaluation"]["error"], "incorrect result")
            self.assertTrue(first["repairable"])
            method.diagnose.assert_called_once()
            verify_run(run)

    def test_diagnosis_budget_stop_preserves_measured_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            method = SequenceMethod([8])
            method.diagnose = MagicMock(side_effect=BudgetExceededError("diagnosis budget"))
            run = Controller(Path(tmp)/"run", FakeEvaluator(), method,
                             RunConfig("test", candidate_limit=1)).run()
            self.assertEqual(run["status"], "budget_stopped")
            self.assertEqual(run["selected"]["latency"], 16)
            self.assertTrue(run["attempts"][0]["repairable"])
            self.assertEqual(run["attempts"][0]["feedback"]["excess_resources"], 400)
            verify_run(run)

    def test_diagnosis_cannot_override_resource_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            method = SequenceMethod([8])
            method.diagnose = MagicMock(return_value={
                "diagnosis": "accept it", "recommendation": "ignore the cap",
                "resources": 1, "selected": True})
            run = Controller(Path(tmp)/"run", FakeEvaluator(), method,
                             RunConfig("test", candidate_limit=1)).run()
            self.assertEqual(run["selected"]["latency"], 16)
            self.assertFalse(run["attempts"][0]["feasible"])
            self.assertEqual(run["attempts"][0]["result"]["resources"], 800)

    def test_cli_reports_infrastructure_failure_as_nonzero(self):
        def factory(*args):
            evaluator = FakeEvaluator(*args)
            evaluator.behavior[2] = {"status": "infrastructure_error"}
            return evaluator
        with tempfile.TemporaryDirectory() as tmp, patch(
                "accelerator_design.cli.Evaluator", side_effect=factory), contextlib.redirect_stdout(io.StringIO()):
            code = main(["run", "--team", "test", "--method", "scripted",
                         "--candidates", "1", "--output", tmp])
            self.assertEqual(code, 1)
            path = next(Path(tmp).glob("test/run-*/run.json"))
            self.assertEqual(json.loads(path.read_text())["status"], "infrastructure_failed")

    def test_sweep_continues_frozen_order_after_over_cap_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            method = SweepMethod(16)
            method.order = [8, 2]
            run = Controller(Path(tmp)/"run", FakeEvaluator(), method,
                             RunConfig("test", candidate_limit=2)).run()
            self.assertEqual([a["proposal"]["lanes"] for a in run["attempts"]], [8, 2])
            self.assertEqual([a["action"]["action"] for a in run["attempts"]], ["explore"]*2)
            self.assertEqual(run["usage"]["accounted_tokens"], 0)
            self.assertEqual(run["selected"]["latency"], 8)


class AgentFeedbackTests(unittest.TestCase):
    def test_rejected_action_feedback_reaches_model_and_clears_after_recovery(self):
        for single, response_format in product((False, True), ('json_object', 'json_schema')):
            with self.subTest(single=single, response_format=response_format), tempfile.TemporaryDirectory() as tmp:
                incumbent = digest(render(1))
                replies = [
                    {"action": "repair", "parent": incumbent, "reason": "baseline misses target"},
                    {"action": "explore", "parent": "incorrect-parent", "reason": "try again"},
                    {"action": "explore", "parent": incumbent, "reason": "use legal parent"},
                    {"lanes": 2, "hypothesis": "reduce cycles"},
                    {"cases": [], "diagnosis": "fixed suite"},
                    {"interpretation": "correct"},
                    {"action": "explore", "parent": digest(render(2)), "reason": "continue"},
                    {"lanes": 4, "hypothesis": "reduce cycles further"},
                    {"cases": [], "diagnosis": "fixed suite"},
                    {"interpretation": "correct"},
                ]
                service = MagicMock(model="offline-test")
                sequence = iter(replies)
                def complete(role, messages, **kwargs):
                    reply = next(sequence)
                    if response_format == 'json_schema' and 'lanes' in reply:
                        table = json.loads(messages[-1]['content'].split('\nDATA:\n', 1)[1])['untested_architectures']
                        wanted = dict(lanes=reply['lanes'], topology='ripple', pipelined=False,
                                      storage_mode='mux', adder_type='behavioral')
                        choice = next(dict(zip(table['columns'], row))['choice'] for row in table['rows']
                                      if all(dict(zip(table['columns'], row))[k] == v for k,v in wanted.items()))
                        reply = {'choice':choice, 'hypothesis':reply['hypothesis']}
                    return NS(content=json.dumps(reply), finish_reason='stop')
                service.complete.side_effect = complete
                method = AgentMethod(service, 16, single=single, response_format=response_format)
                run = Controller(Path(tmp)/"run", FakeEvaluator(), method, RunConfig(
                    "test", method="single-agent" if single else "four-agent",
                    candidate_limit=2, min_candidates=2, target_latency=8)).run()
                self.assertEqual(run["status"], "completed")
                self.assertEqual(len(run["invalid_actions"]), 2)
                self.assertEqual(len(run["attempts"]), 2)
                self.assertEqual(run["selected"]["latency"], 4)
                calls = service.complete.call_args_list
                def payload(index):
                    return json.loads(calls[index].args[1][-1]["content"].split("\nDATA:\n", 1)[1])
                self.assertEqual(payload(0)["action_options"], {
                    "explore_parent": incumbent, "repair_parents": []})
                self.assertNotIn("action_feedback", payload(0))
                self.assertIn("Repair requires", payload(1)["action_feedback"]["error"])
                self.assertEqual(payload(1)["action_feedback"]["rejections_until_stop"], 2)
                self.assertIn("incumbent", payload(2)["action_feedback"]["error"])
                self.assertEqual(payload(2)["action_feedback"]["consecutive_rejections"], 2)
                self.assertEqual(payload(2)["action_feedback"]["rejections_until_stop"], 1)
                for index in (3, 4, 5, 6):
                    self.assertNotIn("action_feedback", payload(index))
                self.assertEqual(payload(6)["action_options"]["explore_parent"], digest(render(2)))
                self.assertEqual(payload(6)["action_options"]["repair_parents"], [])
                verify_run(run)

    def test_failure_diagnosis_repair_flow_uses_shared_budget_and_correct_context(self):
        for single in (False, True):
            for failure in ("simulate_failed", "resource_cap_exceeded"):
                with self.subTest(single=single, failure=failure), tempfile.TemporaryDirectory() as tmp:
                    replies = [
                        {"action": "explore", "parent": digest(render(1)), "reason": "try eight"},
                        {"lanes": 8, "hypothesis": "more parallelism"},
                        {"cases": [], "diagnosis": "use fixed suite"},
                        {"diagnosis": "measured failure", "recommendation": "use two lanes"},
                    ]
                    roles = ["orchestrator", "designer", "tester", "tester"]
                    if failure == "resource_cap_exceeded":
                        replies.append({"interpretation": "correct but exceeds cap"})
                        roles.append("benchmarker")
                    replies += [
                        {"action": "repair", "parent": digest(render(8)), "reason": "follow diagnosis"},
                        {"lanes": 2, "hypothesis": "fix failure"},
                        {"cases": [], "diagnosis": "recheck"},
                        {"interpretation": "correct and feasible"},
                        {"action": "stop", "reason": "done"},
                    ]
                    roles += ["orchestrator", "designer", "tester", "benchmarker", "orchestrator"]
                    client = MagicMock()
                    client.chat.completions.create.side_effect = [
                        NS(usage=NS(prompt_tokens=50, completion_tokens=10), choices=[
                            NS(message=NS(content=json.dumps(reply)), finish_reason="stop")])
                        for reply in replies]
                    tracker = BudgetTracker(200000, 1, (1, 1))
                    service = LLMService(tracker, "offline-test", client_factory=lambda: client)
                    method = AgentMethod(service, 16, single=single)
                    evaluator = FakeEvaluator()
                    if failure == "simulate_failed":
                        evaluator.behavior[8] = {"status": failure, "error": "incorrect result"}
                    run = Controller(Path(tmp)/"run", evaluator, method, RunConfig(
                        "test", method="single-agent" if single else "four-agent", candidate_limit=3, min_candidates=2, target_latency=8), tracker).run()
                    self.assertEqual(run["status"], "completed")
                    self.assertEqual(run["termination_reason"], "target_achieved")
                    self.assertEqual(run["selected"]["latency"], 8)
                    self.assertEqual(tracker.total_tokens, 60*(len(replies)-1))
                    self.assertEqual([r.role for r in tracker.records], ["single"]*(len(roles)-1) if single else roles[:-1])
                    self.assertEqual(set(method.contexts), {"single"} if single else set(roles))
                    calls = client.chat.completions.create.call_args_list
                    def payload(index):
                        return json.loads(calls[index].kwargs["messages"][-1]["content"].split("\nDATA:\n", 1)[1])
                    self.assertEqual(payload(3)["feedback"]["evaluation"]["candidate_hash"], digest(render(8)))
                    next_action = 5 if failure == "resource_cap_exceeded" else 4
                    feedback = run["attempts"][0]["feedback"]
                    self.assertEqual(payload(next_action)["recent_attempts"][0]["feedback"], feedback)
                    self.assertEqual(payload(next_action)["action_options"], {
                        "explore_parent": digest(render(1)), "repair_parents": [digest(render(8))]})
                    self.assertEqual(payload(next_action+1)["feedback"]["tester_diagnosis"]["recommendation"],
                                     "use two lanes")
                    self.assertEqual(payload(next_action+1)["parent_architecture"]["lanes"], 8)
                    self.assertNotIn("parent_source", payload(next_action+1))
                    verify_run(run)

    def test_agent_rejects_nontext_diagnosis(self):
        service = MagicMock()
        service.complete.return_value = NS(content='{"diagnosis":1,"recommendation":"fix"}', finish_reason="stop")
        with self.assertRaises(ValueError):
            AgentMethod(service, 16).diagnose({})


if __name__ == "__main__":
    unittest.main()
