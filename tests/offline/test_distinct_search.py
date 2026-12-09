"""Distinct RTL search must save downstream work without erasing attempt cost."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

from accelerator_design.agents.context import role_payload
from accelerator_design.agents.methods import AgentMethod
from accelerator_design.baselines.templates import render
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.records import digest
from accelerator_design.core.llm import BudgetTracker, LLMService
from accelerator_design.core.sessions import load_previous
from test_pipeline import FakeEvaluator, SequenceMethod


class DistinctSearchTests(unittest.TestCase):
    def test_duplicate_keeps_paid_decision_cost_without_requesting_downstream_roles(self):
        for single in (False, True):
            with self.subTest(single=single), tempfile.TemporaryDirectory() as temp:
                replies = []
                parent = digest(render(1))
                for index, lanes in enumerate((2, 2, 4)):
                    replies += [{'action': 'explore', 'parent': parent, 'reason': 'test'},
                                {'lanes': lanes, 'hypothesis': 'test'}]
                    if index != 1:
                        replies += [{'cases': [], 'diagnosis': 'fixed suite'}, {'interpretation': 'checked'}]
                        parent = digest(render(lanes))
                client = MagicMock()
                client.chat.completions.create.side_effect = [NS(
                    usage=NS(prompt_tokens=50, completion_tokens=10),
                    choices=[NS(message=NS(content=json.dumps(reply)), finish_reason='stop')]) for reply in replies]
                tracker = BudgetTracker(200000, 1, (1, 1))
                method = AgentMethod(LLMService(tracker, 'offline-test', client_factory=lambda: client),
                                     16, single=single)
                run = Controller(Path(temp)/'run', FakeEvaluator(), method,
                    RunConfig('test', method='single-agent' if single else 'four-agent', candidate_limit=3),
                    tracker).run()
                self.assertEqual(run['status'], 'completed')
                self.assertEqual(client.chat.completions.create.call_count, 10)
                self.assertEqual(run['usage']['accounted_tokens'], 600)
                self.assertAlmostEqual(run['usage']['estimated_cost_usd'], 0.0006)
                self.assertEqual(run['attempts'][1]['status'], 'duplicate_proposal')
                expected = ['orchestrator', 'designer', 'tester', 'benchmarker',
                            'orchestrator', 'designer', 'orchestrator', 'designer', 'tester', 'benchmarker']
                self.assertEqual([r.role for r in tracker.records], ['single']*10 if single else expected)

    def test_agent_repeats_charge_attempts_but_skip_downstream_roles(self):
        for method_name in ('single-agent', 'four-agent', 'four-agent-no-supplemental'):
            with self.subTest(method=method_name), tempfile.TemporaryDirectory() as temp:
                evaluator = FakeEvaluator()
                method = SequenceMethod([2, 2, 1, 4])
                method.tests = MagicMock(wraps=method.tests)
                method.interpret = MagicMock(wraps=method.interpret)
                method.diagnose = MagicMock(wraps=method.diagnose)
                run = Controller(Path(temp)/'run', evaluator, method,
                    RunConfig('test', method=method_name, candidate_limit=4)).run()
                self.assertEqual(run['status'], 'completed')
                self.assertEqual(len(run['attempts']), 4)
                self.assertEqual(run['progress']['distinct_evaluated'], 2)
                self.assertEqual(evaluator.calls, 3)  # Baseline plus two designs.
                self.assertEqual(method.tests.call_count, 2)
                self.assertEqual(method.interpret.call_count, 2)
                method.diagnose.assert_not_called()
                for index, previous in ((1, 1), (2, 'baseline')):
                    attempt = run['attempts'][index]
                    self.assertEqual(attempt['status'], 'duplicate_proposal')
                    self.assertEqual(attempt['duplicate_of'], previous)
                    self.assertNotIn('result', attempt)
                    self.assertFalse(attempt['repairable'])
                self.assertEqual(run['selected']['candidate_hash'], digest(render(4)))

    def test_equivalent_parameters_are_detected_by_generated_source(self):
        proposals = [dict(lanes=4, adder_type='carry_save', topology=topology)
                     for topology in ('ripple', 'tree')]
        self.assertEqual(render(**proposals[0]), render(**proposals[1]))
        with tempfile.TemporaryDirectory() as temp:
            method = SequenceMethod([])
            method.proposal = MagicMock(side_effect=proposals)
            evaluator = FakeEvaluator()
            controller = Controller(Path(temp)/'run', evaluator, method,
                RunConfig('test', method='four-agent', candidate_limit=2))
            run = controller.run()
            self.assertEqual(run['attempts'][1]['status'], 'duplicate_proposal')
            self.assertEqual(evaluator.calls, 2)
            options = controller.state()['untested_architectures']
            hashes = [digest(render(**p)) for p in options]
            self.assertEqual(len(hashes), len(set(hashes)))
            self.assertNotIn(digest(render(**proposals[0])), hashes)
            self.assertNotIn(digest(render(1)), hashes)

    def test_failed_tester_does_not_remove_unevaluated_architecture(self):
        with tempfile.TemporaryDirectory() as temp:
            method = SequenceMethod([2, 2])
            method.proposal = MagicMock(wraps=method.proposal)
            method.tests = MagicMock(side_effect=[ValueError('bad vectors'), {'cases': []}])
            evaluator = FakeEvaluator()
            run = Controller(Path(temp)/'run', evaluator, method,
                RunConfig('test', method='four-agent', candidate_limit=2)).run()
            self.assertEqual(run['attempts'][1]['result']['status'], 'pass')
            self.assertEqual(evaluator.calls, 2)
            next_state = method.proposal.call_args_list[1].args[0]
            self.assertIn(digest(render(2)), [digest(render(**p)) for p in next_state['untested_architectures']])

    def test_unchanged_failed_design_is_not_an_effective_repair(self):
        with tempfile.TemporaryDirectory() as temp:
            method = SequenceMethod([8, 8, 2], ['explore', 'repair', 'repair'])
            method.diagnose = MagicMock(wraps=method.diagnose)
            evaluator = FakeEvaluator()
            evaluator.behavior[8] = {'status': 'simulate_failed', 'latency': None, 'resources': None}
            run = Controller(Path(temp)/'run', evaluator, method,
                RunConfig('test', method='four-agent', candidate_limit=3)).run()
            method.diagnose.assert_called_once()
            self.assertEqual(evaluator.calls, 3)
            self.assertEqual(run['attempts'][1]['status'], 'duplicate_proposal')
            self.assertEqual(run['attempts'][1]['feedback']['evaluation']['status'], 'simulate_failed')
            self.assertEqual(run['selected']['candidate_hash'], digest(render(2)))

    def test_continuation_remembers_evaluated_designs(self):
        with tempfile.TemporaryDirectory() as temp:
            first = Controller(Path(temp)/'first', FakeEvaluator(), SequenceMethod([2]),
                RunConfig('test', method='four-agent', candidate_limit=1))
            first.data['cli_arguments'] = {'command': 'run'}
            first.run()
            parent = Path(temp)/'first/run.json'
            before = parent.read_bytes()
            previous = load_previous(parent)
            evaluator = FakeEvaluator()
            second = Controller(Path(temp)/'second', evaluator, SequenceMethod([2, 4]),
                RunConfig('test', method='four-agent', candidate_limit=3), previous=previous).run()
            self.assertEqual(second['attempts'][1]['status'], 'duplicate_proposal')
            self.assertEqual(second['progress']['distinct_evaluated'], 2)
            self.assertEqual(evaluator.calls, 3)  # Baseline, incumbent, new design.
            self.assertEqual(parent.read_bytes(), before)

    def test_designer_gets_choices_while_orchestrator_gets_remaining_count(self):
        options = [{'lanes': 2, 'topology': 'ripple', 'pipelined': False,
                    'storage_mode': 'mux', 'adder_type': 'behavioral'}]
        for role in ('orchestrator', 'designer', 'tester', 'benchmarker'):
            with self.subTest(role=role):
                payload = role_payload(role, {'untested_architectures': options})
                if role == 'designer':
                    table = payload['untested_architectures']
                    self.assertEqual(dict(zip(table['columns'], table['rows'][0])), options[0])
                else:
                    self.assertNotIn('untested_architectures', payload)
                if role == 'orchestrator':
                    self.assertEqual(payload['untested_architecture_count'], 1)
                    self.assertEqual(role_payload(role, {'untested_architectures': []})['untested_architecture_count'], 0)
                else:
                    self.assertNotIn('untested_architecture_count', payload)
                self.assertEqual(len(options), 1)
