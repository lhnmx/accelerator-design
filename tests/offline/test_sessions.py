"""Persistent loop regression tests: no paid requests or hardware required."""
import copy
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from types import SimpleNamespace

from test_pipeline import FakeEvaluator, SequenceMethod
from accelerator_design.cli import main
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.llm import BudgetTracker, BudgetExceededError
from accelerator_design.core.records import digest, write_json
from accelerator_design.core.sessions import load_previous, restore_usage, revised_limits, continuation_attempt_limit, continuation_budget_issue
from accelerator_design.agents.methods import SweepMethod


class SessionTests(unittest.TestCase):
    def test_slow_initialization_cannot_authorize_a_model_call_past_shared_deadline(self):
        clock = [100.0]
        def slow_evaluator(root, config, runner):
            clock[0] += 241
            evaluator = FakeEvaluator(root, config, runner)
            evaluator.runner = runner
            return evaluator
        method = SequenceMethod([2])
        method.response_format = 'json_object'
        method.service = SimpleNamespace(timeout=60)
        method.action = MagicMock(wraps=method.action)
        with tempfile.TemporaryDirectory() as temp, \
             patch('time.monotonic', side_effect=lambda: clock[0]), \
             patch('accelerator_design.cli.Evaluator', side_effect=slow_evaluator), \
             patch('accelerator_design.cli.AgentMethod', return_value=method), \
             patch('sys.stdout', new=io.StringIO()):
            main(['run', '--team', 'test', '--output', temp, '--run-id', 'slow',
                '--method', 'four-agent', '--live', '--provider', 'openai', '--model', 'test',
                '--dollars-per-run', '1', '--input-usd-per-million', '1', '--output-usd-per-million', '1',
                '--wall-seconds', '300', '--candidates', '1'])
            run = json.loads((Path(temp)/'test/slow/run.json').read_text())
        method.action.assert_not_called()
        self.assertEqual(run['status'], 'budget_stopped')
        self.assertEqual(run['budget_stop']['code'], 'wall_time')
        self.assertEqual(run['budget_stop']['wall_seconds_remaining'], 59)
        self.assertEqual(run['wall_seconds'], 241)

    def test_continuation_charges_initialization_in_each_segment(self):
        clock = [100.0]
        def slow_evaluator(root, config, runner):
            clock[0] += 20
            evaluator = FakeEvaluator(root, config, runner)
            evaluator.runner = runner
            return evaluator
        def method_factory(*args, **kwargs):
            method = SequenceMethod([2, 4])
            method.response_format = 'json_object'
            method.service = SimpleNamespace(timeout=60)
            def interpret(state):
                clock[0] += 10
                return {'interpretation': 'offline'}
            method.interpret = interpret
            return method
        with tempfile.TemporaryDirectory() as temp, \
             patch('time.monotonic', side_effect=lambda: clock[0]), \
             patch('accelerator_design.cli.Evaluator', side_effect=slow_evaluator), \
             patch('accelerator_design.cli.AgentMethod', side_effect=method_factory), \
             patch('sys.stdout', new=io.StringIO()):
            main(['run', '--team', 'test', '--output', temp, '--run-id', 'one',
                '--method', 'four-agent', '--live', '--provider', 'openai', '--model', 'test',
                '--dollars-per-run', '1', '--input-usd-per-million', '1', '--output-usd-per-million', '1',
                '--wall-seconds', '300', '--candidates', '1'])
            parent = Path(temp)/'test/one/run.json'
            original = parent.read_bytes()
            clock[0] += 1000  # Time while paused/completed is not execution time.
            main(['run', '--team', 'test', '--output', temp, '--resume', str(parent),
                  '--run-id', 'two', '--candidates', '2'])
            second = json.loads((Path(temp)/'test/two/run.json').read_text())
            self.assertEqual(parent.read_bytes(), original)
        self.assertEqual(json.loads(original)['wall_seconds'], 30)
        # The duplicate proposal is skipped; only the new design takes 10 seconds.
        self.assertEqual(second['wall_seconds'], 60)

    def test_evaluator_change_rejected_before_claiming_or_launching_child(self):
        from accelerator_design.tools.evaluator import evaluation_fingerprint
        with tempfile.TemporaryDirectory() as temp, patch('accelerator_design.cli.Evaluator', FakeEvaluator):
            with patch('sys.stdout', new=io.StringIO()):
                main(['run', '--team', 'test', '--output', temp, '--candidates', '1', '--run-id', 'one'])
            parent = Path(temp)/'test/one/run.json'
            data = json.loads(parent.read_text())
            baseline = data['baseline']
            baseline['evaluation_settings'] = {'length': 16}
            baseline['tool_versions'] = {'iverilog': 'test', 'vvp': 'test', 'yosys': 'test'}
            baseline['config_hash'] = evaluation_fingerprint(baseline['evaluation_settings'], baseline['tool_versions'])
            data.pop('selection_digest')
            data['selection_digest'] = digest(data)
            write_json(parent, data)
            self.assertEqual(load_previous(parent)['run_id'], 'one')
            before = parent.read_bytes()
            with patch('accelerator_design.core.sessions.evaluation_fingerprint', return_value='changed'), \
                 patch('accelerator_design.cli.execute_run') as execute, \
                 patch('sys.stderr', new=io.StringIO()) as errors, self.assertRaises(SystemExit):
                main(['run', '--team', 'test', '--output', temp, '--resume', str(parent), '--run-id', 'two'])
            self.assertIn('Evaluator implementation changed', errors.getvalue())
            execute.assert_not_called()
            self.assertFalse((parent.parent/'continued-to.json').exists())
            self.assertFalse((parent.parent.parent/'two').exists())
            self.assertEqual(parent.read_bytes(), before)

    def test_continuation_requires_remaining_process_budgets(self):
        data = {'config': {'method': 'four-agent'}, 'cli_arguments': {'wall_seconds': 100, 'model_timeout': 30, 'tool_calls': 20},
                'wall_seconds': 80, 'tool_calls': 10}
        self.assertIn('wall time', continuation_budget_issue(data))
        data['wall_seconds'] = 10
        data['tool_calls'] = 20
        self.assertIn('tool-call', continuation_budget_issue(data))
        data['tool_calls'] = 10
        self.assertIsNone(continuation_budget_issue(data))

    def test_wall_limit_has_its_own_stop_code(self):
        with tempfile.TemporaryDirectory() as temp:
            controller = Controller(Path(temp)/'run', FakeEvaluator(), SequenceMethod([2]), RunConfig('test'))
            controller.deadline = time.monotonic()-1
            result = controller.run()
            self.assertEqual(result['status'], 'setup_failed')
            self.assertEqual(result['budget_stop']['code'], 'wall_time')
            self.assertEqual(result['budget_stop']['wall_seconds_remaining'], 0)

    def test_tool_limit_is_not_presented_as_model_spending(self):
        with tempfile.TemporaryDirectory() as temp:
            evaluator = FakeEvaluator()
            evaluator.behavior[2] = {'status': 'tool_budget', 'resources': None}
            result = Controller(Path(temp)/'run', evaluator, SequenceMethod([2]), RunConfig('test')).run()
            self.assertEqual(result['status'], 'budget_stopped')
            self.assertEqual(result['budget_stop']['code'], 'tool_budget')
            self.assertIn('tool-call', result['budget_stop']['message'])

    def test_revised_limits_require_explicit_increases(self):
        saved = {'tokens': 50000, 'dollars_per_run': 10}
        self.assertEqual(revised_limits(saved), (50000, 10))
        self.assertEqual(revised_limits(saved, 100000), (100000, 10))
        self.assertEqual(revised_limits(saved, dollar_limit=20), (50000, 20))
        for tokens, dollars in [(49999, None), (True, None), (None, 9), (None, float('inf'))]:
            with self.subTest(tokens=tokens, dollars=dollars), self.assertRaises(ValueError):
                revised_limits(saved, tokens, dollars)

    def test_continue_uses_remaining_attempts_or_adds_when_exhausted(self):
        previous = {'status': 'budget_stopped', 'attempts': [{}], 'config': {'candidate_limit': 3}}
        self.assertEqual(continuation_attempt_limit(previous, 6), 3)
        previous['attempts'] = [{}]*3
        self.assertEqual(continuation_attempt_limit(previous, 6), 9)
        previous['status'] = 'completed'
        previous['attempts'] = [{}]
        self.assertEqual(continuation_attempt_limit(previous, 6), 7)
        previous['attempts'] = [{}]*999
        with self.assertRaises(ValueError):
            continuation_attempt_limit(previous, 2)

    def test_cli_budget_extension_preserves_charges_and_parent(self):
        with tempfile.TemporaryDirectory() as temp, patch('accelerator_design.cli.Evaluator', FakeEvaluator):
            tracker = BudgetTracker(1000, 1, (1, 1))
            tracker.record('designer', 'test', 400, 200)
            method = SequenceMethod([2])
            def stop_after_evaluation(state):
                raise BudgetExceededError('Token reservation requires 500; 400 remain', code='request_reservation')
            method.interpret = stop_after_evaluation
            root = Path(temp)/'test/one'
            controller = Controller(root, FakeEvaluator(), method,
                RunConfig('test', method='four-agent', candidate_limit=3), tracker)
            from accelerator_design.cli import parser
            saved = vars(parser().parse_args(['run', '--team', 'test', '--method', 'four-agent',
                '--live', '--provider', 'openai', '--model', 'test', '--tokens', '1000',
                '--dollars-per-run', '1', '--input-usd-per-million', '1', '--output-usd-per-million', '1',
                '--candidates', '3']))
            controller.data['cli_arguments'] = {k: str(v) if isinstance(v, Path) else v for k, v in saved.items()
                if k not in ('resume', 'run_id', 'resume_token_limit', 'resume_dollar_limit')}
            controller.run()
            parent = root/'run.json'
            before = parent.read_bytes()
            resumed_method = SequenceMethod([4, 8])
            resumed_method.response_format = 'json_object'
            with patch('accelerator_design.cli.AgentMethod', return_value=resumed_method), patch('sys.stdout', new=io.StringIO()):
                self.assertEqual(main(['run', '--team', 'test', '--output', temp, '--resume', str(parent),
                    '--run-id', 'two', '--resume-token-limit', '2000']), 0)
            second = json.loads((Path(temp)/'test/two/run.json').read_text())
            self.assertEqual(second['status'], 'completed')
            self.assertEqual(second['usage']['accounted_tokens'], 600)
            self.assertAlmostEqual(second['usage']['estimated_cost_usd'], .0006)
            self.assertEqual(second['usage']['token_limit'], 2000)
            self.assertEqual(second['usage']['dollar_limit'], 1)
            self.assertEqual(len(second['attempts']), 3)
            self.assertEqual(second['exploration_start'], 0)
            self.assertEqual(second['budget_revisions'][0]['previous_token_limit'], 1000)
            self.assertEqual(parent.read_bytes(), before)

    def test_extension_without_resume_is_rejected(self):
        with patch('sys.stderr', new=io.StringIO()), self.assertRaises(SystemExit):
            main(['run', '--team', 'test', '--resume-token-limit', '100000'])

    def test_failed_initialization_releases_continuation_claim(self):
        with tempfile.TemporaryDirectory() as temp, patch('accelerator_design.cli.Evaluator', FakeEvaluator):
            with patch('sys.stdout', new=io.StringIO()):
                main(['run', '--team', 'test', '--output', temp, '--candidates', '1', '--run-id', 'one'])
            parent = Path(temp)/'test/one/run.json'
            with patch('accelerator_design.cli.execute_run', side_effect=ValueError('Missing source')):
                with patch('sys.stderr', new=io.StringIO()), self.assertRaises(SystemExit):
                    main(['run', '--team', 'test', '--output', temp, '--resume', str(parent), '--run-id', 'two'])
            self.assertFalse((parent.parent/'continued-to.json').exists())
            self.assertEqual(load_previous(parent)['run_id'], 'one')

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

    def test_progress_excludes_retested_baseline(self):
        with tempfile.TemporaryDirectory() as temp:
            result = Controller(Path(temp)/'run', FakeEvaluator(), SequenceMethod([1, 2]),
                RunConfig('test', candidate_limit=2)).run()
            self.assertEqual(result['progress']['distinct_evaluated'], 1)
            self.assertEqual(result['progress']['segment_distinct_evaluated'], 1)
            self.assertFalse(result['progress']['minimum_met'])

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

    def test_control_during_final_role_is_honored_after_saving_response(self):
        for action, expected in (('pause', 'paused'), ('stop', 'stopped')):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)/'run'
                method = SequenceMethod([2])
                tracker = BudgetTracker(10000, 1, (1, 1))
                def final_role(state):
                    tracker.record('benchmarker', 'test', 50, 10)
                    write_json(root/'control.json', {'action': action})
                    return {'interpretation': 'completed paid response'}
                method.interpret = final_role
                controller = Controller(root, FakeEvaluator(), method,
                    RunConfig('test', candidate_limit=1), tracker)
                controller.data['cli_arguments'] = {'command': 'run'}
                run = controller.run()
                self.assertEqual(run['status'], expected)
                self.assertEqual(run['termination_reason'], 'user_' + action)
                self.assertEqual(run['usage']['accounted_tokens'], 60)
                self.assertEqual(run['attempts'][0]['benchmarker']['interpretation'], 'completed paid response')
                self.assertEqual(run['selected']['latency'], 8)
                if action == 'pause':
                    self.assertEqual(load_previous(root/'run.json')['status'], 'paused')
                else:
                    with self.assertRaisesRegex(ValueError, 'Only paused'):
                        load_previous(root/'run.json')

    def test_stop_on_final_skipped_proposal_is_honored(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'
            method = SequenceMethod([2, 2])
            original = method.proposal
            def proposal(state):
                result = original(state)
                if state['attempts_remaining'] == 1:
                    write_json(root/'control.json', {'action': 'stop'})
                return result
            method.proposal = proposal
            run = Controller(root, FakeEvaluator(), method,
                RunConfig('test', method='four-agent', candidate_limit=2)).run()
            self.assertEqual(run['status'], 'stopped')
            self.assertEqual(run['attempts'][1]['status'], 'duplicate_proposal')
            self.assertEqual(run['selected']['latency'], 8)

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
            self.assertEqual(second['progress']['minimum'], 2)
            self.assertEqual(second['exploration_start'], 2)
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
