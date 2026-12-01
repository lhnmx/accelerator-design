"""Persistent loop regression tests: no paid requests or hardware required."""
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_pipeline import FakeEvaluator, SequenceMethod
from accelerator_design.cli import main
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.llm import BudgetTracker
from accelerator_design.core.records import digest, write_json
from accelerator_design.core.sessions import load_previous, restore_usage
from accelerator_design.agents.methods import SweepMethod


class SessionTests(unittest.TestCase):
    def test_agent_cannot_quit_after_first_candidate(self):
        with tempfile.TemporaryDirectory() as temp:
            method = SequenceMethod([2, 4, 8], ['explore', 'stop', 'stop'])
            result = Controller(Path(temp)/'run', FakeEvaluator(), method,
                RunConfig('test', method='four-agent', candidate_limit=3)).run()
            self.assertEqual(len(result['attempts']), 3)
            self.assertEqual(len(result['stop_recommendations']), 2)
            self.assertEqual(result['termination_reason'], 'candidate_limit')

    def test_stagnation_uses_distinct_evaluations(self):
        with tempfile.TemporaryDirectory() as temp:
            result = Controller(Path(temp)/'run', FakeEvaluator(), SequenceMethod([2, 4, 8, 16, 1]),
                RunConfig('test', method='four-agent', candidate_limit=6, patience=2)).run()
            self.assertEqual(result['termination_reason'], 'stagnation')
            self.assertEqual(len(result['attempts']), 4)

    def test_duplicates_do_not_satisfy_minimum(self):
        with tempfile.TemporaryDirectory() as temp:
            result = Controller(Path(temp)/'run', FakeEvaluator(), SequenceMethod([2, 2, 2], ['stop']*3),
                RunConfig('test', method='four-agent', candidate_limit=3, patience=1)).run()
            self.assertEqual(len(result['attempts']), 3)
            self.assertEqual(result['progress']['distinct_evaluated'], 1)

    def test_pause_then_linked_continue_revalidates_and_preserves_parent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'first'
            method = SequenceMethod([2])
            original = method.interpret
            def pause(state):
                write_json(root/'control.json', {'action': 'pause'})
                return original(state)
            method.interpret = pause
            config = RunConfig('test', candidate_limit=3)
            controller = Controller(root, FakeEvaluator(), method, config)
            controller.data['cli_arguments'] = {'command': 'run'}
            first = controller.run()
            self.assertEqual(first['status'], 'paused')
            before = (root/'run.json').read_bytes()
            previous = load_previous(root/'run.json')
            evaluator = FakeEvaluator()
            second = Controller(Path(temp)/'next', evaluator, SequenceMethod([4, 8]), config, previous=previous).run()
            self.assertEqual(second['parent_run_id'], 'first')
            self.assertEqual(second['session_id'], 'first')
            self.assertEqual(len(second['attempts']), 3)
            self.assertGreaterEqual(evaluator.calls, 4)  # baseline, incumbent, two new attempts
            self.assertGreaterEqual(second['wall_seconds'], first['wall_seconds'])
            self.assertEqual((root/'run.json').read_bytes(), before)

    def test_pause_before_resume_validation_keeps_incumbent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'first'
            controller = Controller(root, FakeEvaluator(), SequenceMethod([2]), RunConfig('test', candidate_limit=1))
            controller.data['cli_arguments'] = {'command': 'run'}
            first = controller.run()
            previous = load_previous(root/'run.json')
            next_root = Path(temp)/'next'
            resumed = Controller(next_root, FakeEvaluator(), SequenceMethod([4]),
                                 RunConfig('test', candidate_limit=2), previous=previous)
            write_json(next_root/'control.json', {'action': 'pause'})
            result = resumed.run()
            self.assertEqual(result['status'], 'paused')
            self.assertEqual(result['selected']['candidate_hash'], first['selected']['candidate_hash'])
            self.assertTrue(result['revalidation_pending'])
            self.assertTrue((next_root/'candidates'/ (result['selected']['candidate_hash']+'.sv')).exists())

    def test_stop_during_role_preserves_usage_and_incumbent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'
            method = SequenceMethod([2])
            def action(state):
                write_json(root/'control.json', {'action': 'stop'})
                return {'action': 'explore', 'parent': state['best_hash']}
            method.action = action
            result = Controller(root, FakeEvaluator(), method, RunConfig('test')).run()
            self.assertEqual(result['status'], 'stopped')
            self.assertEqual(result['selected']['latency'], 16)

    def test_restored_budget_does_not_reset_unknown_usage(self):
        tracker = BudgetTracker(1000, 1, (1, 1))
        r = tracker.reserve('tester', 'test', 100, 100)
        tracker.reconcile(r, 60, 40)
        new = BudgetTracker(1000, 1, (1, 1))
        restore_usage(new, tracker.to_dict())
        self.assertEqual(new.total_tokens, 100)
        self.assertEqual(new.total_cost_usd, tracker.total_cost_usd)
        tracker.blocked = True
        from accelerator_design.core.llm import BudgetExceededError
        with self.assertRaises(BudgetExceededError):
            restore_usage(new, tracker.to_dict())

    def test_constraints_apply_to_all_goals(self):
        with tempfile.TemporaryDirectory() as temp:
            result = Controller(Path(temp)/'run', FakeEvaluator(), SequenceMethod([2, 4]),
                RunConfig('test', candidate_limit=2, target_latency=4)).run()
            self.assertFalse(result['attempts'][0]['feasible'])
            self.assertTrue(result['attempts'][1]['feasible'])
            self.assertEqual(result['selected']['latency'], 4)

    def test_cli_continuation_and_branch_claim(self):
        with tempfile.TemporaryDirectory() as temp, patch('accelerator_design.cli.Evaluator', FakeEvaluator):
            argv = ['run', '--team', 'test', '--output', temp, '--method', 'sweep', '--candidates', '2', '--run-id', 'one']
            with patch('sys.stdout', new=io.StringIO()):
                self.assertEqual(main(argv), 0)
                parent = Path(temp)/'test/one/run.json'
                self.assertEqual(main(['run', '--team', 'test', '--output', temp, '--resume', str(parent),
                                       '--candidates', '2', '--run-id', 'two']), 0)
            second = json.loads((Path(temp)/'test/two/run.json').read_text())
            self.assertEqual(len(second['attempts']), 4)
            self.assertEqual(second['parent_run_id'], 'one')
            with self.assertRaisesRegex(ValueError, 'already has a continuation'):
                load_previous(parent)

    def test_tamper_and_comparison_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'
            controller = Controller(root, FakeEvaluator(), SequenceMethod([2]), RunConfig('test', candidate_limit=1))
            controller.data['cli_arguments'] = {'command': 'run'}
            controller.run()
            (Path(temp)/'plan.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, 'held-out'):
                load_previous(root/'run.json')
            (Path(temp)/'plan.json').unlink()
            data = json.loads((root/'run.json').read_text()); data['status'] = 'paused'
            write_json(root/'run.json', data)
            with self.assertRaisesRegex(ValueError, 'intact'):
                load_previous(root/'run.json')

    def test_constraint_alone_does_not_end_optimization(self):
        with tempfile.TemporaryDirectory() as temp:
            result = Controller(Path(temp)/'run', FakeEvaluator(), SequenceMethod([2, 4, 8, 16]),
                RunConfig('test', method='four-agent', candidate_limit=4, target_area=400)).run()
            self.assertEqual(len(result['attempts']), 4)
            self.assertNotEqual(result['termination_reason'], 'target_achieved')

    def test_evaluator_drift_blocks_resume(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'
            controller = Controller(root, FakeEvaluator(), SequenceMethod([2]), RunConfig('test', candidate_limit=1))
            controller.data['cli_arguments'] = {'command': 'run'}
            controller.run()
            previous = load_previous(root/'run.json')
            evaluator = FakeEvaluator(); evaluator.config_hash = 'changed'
            result = Controller(Path(temp)/'next', evaluator, SequenceMethod([4]),
                                RunConfig('test', candidate_limit=2), previous=previous).run()
            self.assertEqual(result['status'], 'run_failed')
            self.assertIn('changed', result['termination_reason'])
