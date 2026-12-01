"""Paid-request accounting must survive abrupt exit without another checkpoint."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from accelerator_design.core.llm import BudgetExceededError, BudgetTracker, LLMService, read_usage_journal
from accelerator_design.core.records import write_json
from test_dashboard import server


class UsageJournalTests(unittest.TestCase):
    def test_keyboard_interrupt_before_transport_releases_unsent_reservation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'usage.json'
            tracker = BudgetTracker(10000, 1, (1, 1))
            tracker.bind_journal(path)
            service = LLMService(tracker, 'test', client_factory=MagicMock(side_effect=KeyboardInterrupt))
            with self.assertRaises(KeyboardInterrupt):
                service.complete('tester', [{'role':'user', 'content':'x'}])
            usage = read_usage_journal(path, path.parent.name)
            self.assertEqual(usage['records'], [])
            self.assertEqual(usage['accounted_tokens'], 0)
            self.assertFalse(usage['blocked'])

    def test_keyboard_interrupt_during_transport_blocks_service_reuse(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'usage.json'
            tracker = BudgetTracker(10000, 1, (1, 1))
            tracker.bind_journal(path)
            client = MagicMock()
            client.chat.completions.create.side_effect = KeyboardInterrupt
            service = LLMService(tracker, 'test', client_factory=lambda: client)
            with self.assertRaises(KeyboardInterrupt):
                service.complete('tester', [{'role':'user', 'content':'x'}])
            usage = read_usage_journal(path, path.parent.name)
            self.assertTrue(usage['blocked'])
            self.assertGreater(usage['retained_reservation_tokens'], 0)
            self.assertEqual(usage['records'][0]['state'], 'unknown_usage_reservation_retained')
            with self.assertRaises(BudgetExceededError):
                service.complete('tester', [{'role':'user', 'content':'x'}])
            self.assertEqual(client.chat.completions.create.call_count, 1)

    def test_interrupted_controller_freezes_the_uncertain_usage(self):
        from accelerator_design.agents.methods import AgentMethod
        from accelerator_design.core.controller import Controller, RunConfig
        from accelerator_design.experiments import verify_run
        from test_pipeline import FakeEvaluator
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'
            client = MagicMock()
            client.chat.completions.create.side_effect = KeyboardInterrupt
            tracker = BudgetTracker(200000, 1, (1, 1))
            service = LLMService(tracker, 'test', client_factory=lambda: client)
            controller = Controller(root, FakeEvaluator(), AgentMethod(service, 16),
                                    RunConfig('test', method='four-agent'), tracker)
            with self.assertRaises(KeyboardInterrupt):
                controller.run()
            run = json.loads((root/'run.json').read_text())
            verify_run(run)
            self.assertEqual(run['status'], 'interrupted')
            self.assertTrue(run['usage']['blocked'])
            self.assertEqual(run['usage'], read_usage_journal(root/'usage.json', 'run'))
            self.assertEqual(client.chat.completions.create.call_count, 1)

    def test_failed_journal_write_prevents_client_setup_and_transport(self):
        with tempfile.TemporaryDirectory() as temp:
            tracker = BudgetTracker(10000, 1, (1, 1))
            tracker.bind_journal(Path(temp)/'usage.json')
            factory = MagicMock()
            service = LLMService(tracker, 'test', client_factory=factory)
            with patch.object(tracker, '_persist', side_effect=OSError('disk unavailable')):
                with self.assertRaisesRegex(OSError, 'disk unavailable'):
                    service.complete('tester', [{'role': 'user', 'content': 'x'}])
            factory.assert_not_called()
            self.assertEqual(tracker.records, [])

    def test_unsent_client_setup_failure_releases_the_persisted_reservation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'usage.json'
            tracker = BudgetTracker(10000, 1, (1, 1))
            tracker.bind_journal(path)
            service = LLMService(tracker, 'test', client_factory=MagicMock(side_effect=ValueError('no client')))
            with self.assertRaisesRegex(ValueError, 'no client'):
                service.complete('tester', [{'role': 'user', 'content': 'x'}])
            usage = read_usage_journal(path, path.parent.name)
            self.assertEqual(usage['records'], [])
            self.assertEqual(usage['accounted_tokens'], 0)

    def test_unknown_transport_failure_is_persisted_and_blocks_more_calls(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)/'usage.json'
            tracker = BudgetTracker(10000, 1, (1, 1))
            tracker.bind_journal(path)
            client = MagicMock()
            client.chat.completions.create.side_effect = TimeoutError('injected')
            with self.assertRaises(TimeoutError):
                LLMService(tracker, 'test', client_factory=lambda: client).complete(
                    'tester', [{'role':'user', 'content':'x'}])
            usage = read_usage_journal(path, path.parent.name)
            self.assertTrue(usage['blocked'])
            self.assertGreater(usage['retained_reservation_tokens'], 0)
            self.assertEqual(usage['records'][0]['state'], 'unknown_usage_reservation_retained')

    def test_abrupt_exit_preserves_reservation_or_reported_usage(self):
        script = '''
import os, sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.llm import BudgetTracker, LLMService
from accelerator_design.agents.methods import AgentMethod
from test_pipeline import FakeEvaluator
root, phase = Path(sys.argv[1]), sys.argv[2]
client = MagicMock()
if phase == 'before':
    client.chat.completions.create.side_effect = lambda **kwargs: os._exit(17)
else:
    client.chat.completions.create.return_value = NS(
        usage=NS(prompt_tokens=10, completion_tokens=5), model='resolved-test', id='test-request',
        choices=[NS(message=NS(content='{}'), finish_reason='stop')])
class CrashAfterResponse(LLMService):
    def complete(self, *args, **kwargs):
        answer = super().complete(*args, **kwargs)
        os._exit(18)
tracker = BudgetTracker(200000, 1, (1, 1))
service = CrashAfterResponse(tracker, 'test', client_factory=lambda: client)
Controller(root, FakeEvaluator(), AgentMethod(service, 16),
           RunConfig('test', method='four-agent', candidate_limit=1), tracker).run()
'''
        repo = Path(__file__).resolve().parents[2]
        env = {k:v for k,v in os.environ.items() if k != 'OPENAI_API_KEY'}
        env['PYTHONPATH'] = os.pathsep.join((str(repo/'src'), str(repo/'tests/offline')))
        for phase, code in (('before', 17), ('after', 18)):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)/phase
                child = subprocess.run([sys.executable, '-c', script, str(root), phase],
                    env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
                self.assertEqual(child.returncode, code, child.stderr)
                path = root/'run.json'
                before = path.read_bytes()
                checkpoint = json.loads(before)
                self.assertEqual(checkpoint['usage']['accounted_tokens'], 0)
                self.assertNotIn('frozen_at', checkpoint)
                usage = read_usage_journal(root/'usage.json', root.name)
                if phase == 'before':
                    self.assertGreater(usage['accounted_tokens'], 0)
                    self.assertEqual(usage['accounted_tokens'], usage['retained_reservation_tokens'])
                    self.assertEqual(usage['records'][0]['state'], 'reserved')
                else:
                    self.assertEqual(usage['accounted_tokens'], 15)
                    self.assertEqual(usage['retained_reservation_tokens'], 0)
                    self.assertEqual(usage['records'][0]['response_id'], 'test-request')
                server.record_worker_exit(path, child.returncode)
                viewed = server.get_run_details(path)
                self.assertEqual(viewed['status'], 'interrupted')
                self.assertEqual(viewed['usage'], usage)
                history = server.find_runs(Path(temp))
                self.assertEqual(history[0]['status'], 'interrupted')
                self.assertEqual(history[0]['accounted_tokens'], usage['accounted_tokens'])
                self.assertEqual(path.read_bytes(), before)

    def test_bad_journal_is_visible_and_frozen_records_remain_authoritative(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'; root.mkdir()
            path = root/'run.json'
            record = {'run_id': 'run', 'status': 'running', 'usage': {'accounted_tokens': 20}}
            write_json(path, record)
            write_json(root/'usage.json', {'schema':1, 'run_id':'wrong', 'usage':{}})
            viewed = server.get_run_details(path)
            self.assertIn('usage_journal_error', viewed)
            self.assertEqual(viewed['usage']['accounted_tokens'], 20)
            record.update(frozen_at='test', status='completed')
            write_json(path, record)
            server.record_worker_exit(path, -9)
            self.assertEqual(server.get_run_details(path), record)

    def test_tracker_cannot_write_into_two_sessions(self):
        with tempfile.TemporaryDirectory() as temp:
            tracker = BudgetTracker(10000, 1, (1, 1))
            tracker.bind_journal(Path(temp)/'one/usage.json')
            with self.assertRaisesRegex(ValueError, 'cannot be shared'):
                tracker.bind_journal(Path(temp)/'two/usage.json')

    def test_invalid_exit_marker_does_not_hide_checkpoint_or_claim_a_crash(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'; root.mkdir()
            path = root/'run.json'
            write_json(path, {'run_id': 'run', 'status': 'running'})
            for raw in ('{', '{"schema":1,"run_id":"wrong","returncode":-9}'):
                with self.subTest(raw=raw):
                    (root/'worker-exit.json').write_text(raw)
                    viewed = server.get_run_details(path)
                    self.assertEqual(viewed['status'], 'running')
                    self.assertIn('worker_exit_error', viewed)
                    self.assertEqual(len(server.find_runs(Path(temp))), 1)
