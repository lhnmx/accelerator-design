"""HTTP handler tests without binding ports or launching subprocesses."""
import importlib.util
import io
import json
import tempfile
import unittest
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.records import digest, write_json
from accelerator_design.core.control import control_lock
from test_pipeline import FakeEvaluator, SequenceMethod

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('dashboard_server', ROOT/'dashboard/server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        server.ACTIVE_STATUS.clear()
        server.ACTIVE_STATUS.update(running=False, status='idle')
        self.addCleanup(server.ACTIVE_STATUS.clear)

    def request(self, path, body=None, get=False):
        handler = object.__new__(server.create_handler(self.root))
        raw = json.dumps(body or {}).encode()
        handler.path = path
        handler.headers = {'Content-Length': str(len(raw)), 'Host': '127.0.0.1:8080'}
        handler.rfile = io.BytesIO(raw)
        result = []
        handler.send_json = lambda data, status=200: result.append((status, data))
        if get:
            handler.do_GET()
        else:
            handler.do_POST()
        return result[0]

    def saved_session(self):
        controller = Controller(self.root/'one', FakeEvaluator(), SequenceMethod([2]),
                                RunConfig('test', candidate_limit=1))
        controller.data['cli_arguments'] = {'command': 'run'}
        controller.run()
        return self.root/'one/run.json'

    def test_static_responses_disable_caching_as_well_as_json(self):
        handler = object.__new__(server.create_handler(self.root))
        handler.request_version = 'HTTP/1.1'
        handler.wfile = io.BytesIO()
        handler._headers_buffer = []
        handler.end_headers()
        self.assertIn(b'Cache-Control: no-cache, no-store, must-revalidate\r\n',
                      handler.wfile.getvalue())

    def test_history_uses_same_continuation_validation_as_cli(self):
        path = self.saved_session()
        status, data = self.request('/api/runs/one', get=True)
        self.assertEqual(status, 200)
        self.assertTrue(data['can_continue'])
        self.assertIsNone(data['continuation_unavailable_reason'])
        for marker in ('plan.json', 'selection_manifest.json', 'heldout.json'):
            with self.subTest(marker=marker):
                (self.root/marker).write_text('{}')
                status, data = self.request('/api/runs/one', get=True)
                self.assertFalse(data['can_continue'])
                self.assertIn('held-out', data['continuation_unavailable_reason'])
                (self.root/marker).unlink()
        (path.parent/'continued-to.json').write_text('{}')
        status, data = self.request('/api/runs/one', get=True)
        self.assertFalse(data['can_continue'])
        self.assertIn('latest segment', data['continuation_unavailable_reason'])
        (path.parent/'continued-to.json').unlink()
        saved = json.loads(path.read_text())
        saved['config']['candidate_limit'] = 50
        write_json(path, saved)
        status, data = self.request('/api/runs/one', get=True)
        self.assertFalse(data['can_continue'])
        self.assertIn('intact', data['continuation_unavailable_reason'])

    def test_evaluator_change_is_visible_and_rejected_without_starting_process(self):
        path = self.saved_session()
        saved = json.loads(path.read_text())
        saved['baseline']['evaluation_settings'] = {'length': 16}
        saved['baseline']['tool_versions'] = {'iverilog': 'test'}
        saved.pop('selection_digest')
        saved['selection_digest'] = digest(saved)
        write_json(path, saved)
        before = path.read_bytes()
        status, data = self.request('/api/runs/one', get=True)
        self.assertEqual(status, 200)
        self.assertFalse(data['can_continue'])
        self.assertIn('Evaluator implementation changed', data['continuation_unavailable_reason'])
        self.assertIsNotNone(data['selected_rtl'])
        with patch.object(server.threading, 'Thread') as thread:
            status, data = self.request('/api/continue', {'run_id': 'one'})
        self.assertEqual(status, 400)
        self.assertIn('Evaluator implementation changed', data['error'])
        thread.assert_not_called()
        self.assertFalse(server.ACTIVE_STATUS['running'])
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((path.parent/'continued-to.json').exists())

    def test_external_selection_freeze_disables_continue_with_explanation(self):
        from accelerator_design.experiments import freeze_manifest
        path = self.saved_session()
        freeze_manifest(self.root/'reports', [path], [{'method': 'sweep', 'length': 16}])
        status, data = self.request('/api/runs/one', get=True)
        self.assertEqual(status, 200)
        self.assertFalse(data['can_continue'])
        self.assertIn('frozen for held-out', data['continuation_unavailable_reason'])
        self.assertIsNotNone(data['selected_rtl'])
        with patch.object(server.threading, 'Thread') as thread:
            status, data = self.request('/api/continue', {'run_id': 'one'})
        self.assertEqual(status, 400)
        self.assertIn('frozen for held-out', data['error'])
        thread.assert_not_called()

    def test_duplicate_start_is_rejected(self):
        server.ACTIVE_STATUS['running'] = True
        status, data = self.request('/api/start-run', {'method': 'sweep'})
        self.assertEqual(status, 409)

    def test_sweep_command_and_run_identity(self):
        with patch.object(server.threading, 'Thread') as thread:
            status, data = self.request('/api/start-run', {'method': 'sweep', 'target_latency': 4})
            self.assertEqual(status, 200)
            self.assertEqual(data['run_id'], server.ACTIVE_STATUS['run_id'])
            worker = thread.call_args.kwargs['target']
            with patch.object(server.subprocess, 'run') as process:
                process.return_value.returncode = 0
                worker()
                args = process.call_args.args[0]
                self.assertIn('--target-latency', args)
                self.assertNotIn('--live', args)
                self.assertIn(data['run_id'], args)
                self.assertEqual(process.call_args.kwargs['stdin'], server.subprocess.DEVNULL)

    def test_worker_exit_does_not_leave_a_running_history_record(self):
        with patch.object(server.threading, 'Thread') as thread:
            status, started = self.request('/api/start-run', {'method': 'sweep'})
        self.assertEqual(status, 200)
        path = Path(server.ACTIVE_STATUS['run_path'])
        write_json(path, {'run_id': started['run_id'], 'status': 'running', 'phase': 'designer',
                          'usage': {'accounted_tokens': 100}})
        before = path.read_bytes()
        with patch.object(server.subprocess, 'run') as process:
            process.return_value.returncode = -9
            process.return_value.stderr = ''
            process.return_value.stdout = ''
            thread.call_args.kwargs['target']()
        self.assertFalse(server.ACTIVE_STATUS['running'])
        self.assertEqual(server.ACTIVE_STATUS['status'], 'interrupted')
        server.ACTIVE_STATUS.clear()  # A new dashboard still sees the observed exit.
        status, data = self.request('/api/runs/' + started['record_id'], get=True)
        self.assertEqual(data['status'], 'interrupted')
        self.assertIn('exit code -9', data['termination_reason'])
        self.assertFalse(data['can_continue'])
        self.assertEqual(path.read_bytes(), before)

    def test_paid_mode_requires_explicit_prices(self):
        with patch.dict(server.os.environ, {'OPENAI_API_KEY': 'test-only'}):
            status, _ = self.request('/api/start-run', {'method': 'four-agent', 'model': 'test'})
        self.assertEqual(status, 400)
        self.assertFalse(server.ACTIVE_STATUS['running'])

    def test_status_reads_exact_active_run(self):
        path = self.root/'active/run.json'; path.parent.mkdir()
        path.write_text(json.dumps({'phase': 'tester', 'phase_detail': 'actual active run'}))
        server.ACTIVE_STATUS.update(running=True, run_id='active', run_path=str(path))
        other = self.root/'other/run.json'; other.parent.mkdir()
        other.write_text(json.dumps({'phase': 'designer', 'config': {}}))
        status, data = self.request('/api/status', get=True)
        self.assertEqual(data['phase'], 'tester')
        self.assertEqual(data['run_id'], 'active')

    def test_selected_rtl_matches_hash(self):
        from accelerator_design.core.records import CandidateStore
        path = self.root/'one/run.json'; path.parent.mkdir()
        store = CandidateStore(path.parent/'candidates')
        identity = store.create('module exact_selected; endmodule')
        path.write_text(json.dumps({'run_id': 'one', 'selected': {'candidate_hash': identity}}))
        status, data = self.request('/api/runs/one', get=True)
        self.assertEqual(data['selected_rtl'], 'module exact_selected; endmodule')

    def test_history_identity_distinguishes_repeated_comparison_run_ids(self):
        for group, latency in [('first', 4), ('second', 8)]:
            path = self.root/group/'n16-r0-sweep/run.json'
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({'run_id': 'n16-r0-sweep', 'selected': {'latency': latency}}))
        status, data = self.request('/api/runs/n16-r0-sweep', get=True)
        self.assertEqual(status, 409)
        status, data = self.request('/api/runs/first%2Fn16-r0-sweep', get=True)
        self.assertEqual(status, 200)
        self.assertEqual(data['selected']['latency'], 4)
        self.assertEqual(data['record_id'], 'first/n16-r0-sweep')
        self.assertEqual(len({r['record_id'] for r in server.find_runs(self.root)}), 2)

    def test_pause_writes_only_active_control(self):
        path = self.root/'active/run.json'; path.parent.mkdir()
        server.ACTIVE_STATUS.update(running=True, run_path=str(path))
        status, data = self.request('/api/pause')
        self.assertEqual(status, 200)
        self.assertEqual(json.loads((path.parent/'control.json').read_text())['action'], 'pause')

    def test_pause_cannot_cancel_an_acknowledged_stop(self):
        path = self.root/'active/run.json'; path.parent.mkdir()
        server.ACTIVE_STATUS.update(running=True, run_path=str(path))
        self.assertEqual(self.request('/api/stop')[0], 200)
        status, data = self.request('/api/pause')
        self.assertEqual(status, 409)
        self.assertEqual(data['error'], 'Stop already requested')
        self.assertEqual(json.loads((path.parent/'control.json').read_text())['action'], 'stop')

    def test_request_during_final_role_is_acknowledged_and_honored(self):
        for action, expected in (('pause', 'paused'), ('stop', 'stopped')):
            with self.subTest(action=action):
                root = self.root/action
                method = SequenceMethod([2])
                replies = []
                def final_role(state):
                    replies.append(self.request('/api/' + action))
                    return {'interpretation': 'finished'}
                method.interpret = final_role
                controller = Controller(root, FakeEvaluator(), method, RunConfig('test', candidate_limit=1))
                server.ACTIVE_STATUS.update(running=True, run_path=str(root/'run.json'))
                run = controller.run()
                self.assertEqual(replies[0][0], 200)
                self.assertEqual(run['status'], expected)
                self.assertEqual(run['attempts'][0]['benchmarker']['interpretation'], 'finished')

    def test_request_during_finalization_waits_then_rejects_without_writing_control(self):
        root = self.root/'finalizing'
        controller = Controller(root, FakeEvaluator(), SequenceMethod([2]), RunConfig('test', candidate_limit=1))
        server.ACTIVE_STATUS.update(running=True, run_path=str(root/'run.json'))
        finalizing, request_waiting, release = threading.Event(), threading.Event(), threading.Event()
        def gated_write(path, value):
            if value.get('frozen_at') and not finalizing.is_set():
                finalizing.set()
                if not release.wait(5):
                    raise RuntimeError('test timed out')
            write_json(path, value)
        @contextmanager
        def observed_lock(path):
            request_waiting.set()
            with control_lock(path):
                yield
        with patch('accelerator_design.core.controller.write_json', side_effect=gated_write), \
             patch.object(server, 'control_lock', observed_lock), ThreadPoolExecutor(max_workers=2) as pool:
            pending_run = pool.submit(controller.run)
            try:
                self.assertTrue(finalizing.wait(5))
                pending_request = pool.submit(self.request, '/api/stop')
                self.assertTrue(request_waiting.wait(5))
                self.assertFalse(pending_request.done())
            finally:
                release.set()
            run = pending_run.result(timeout=5)
            status, data = pending_request.result(timeout=5)
        self.assertEqual(run['status'], 'completed')
        self.assertEqual(status, 409)
        self.assertEqual(data['error'], 'Session already finalized')
        self.assertFalse((root/'control.json').exists())

    def test_continue_requires_explicit_total_budget_extension(self):
        previous = {'config': {'team': 'test', 'method': 'four-agent', 'candidate_limit': 6},
            'attempts': [{}]*2, 'status': 'budget_stopped',
            'cli_arguments': {'tokens': 50000, 'dollars_per_run': 10}}
        for explicit in (False, True):
            server.ACTIVE_STATUS.update(running=False)
            with self.subTest(explicit=explicit), patch.object(server, 'find_runs', return_value=[{'run_id': 'old', 'path': '/fake/run.json'}]), \
                 patch.object(server, 'load_previous', return_value=previous), \
                 patch.object(server.threading, 'Thread') as thread, \
                 patch.dict(server.os.environ, {'OPENAI_API_KEY': 'test-only'}):
                status, data = self.request('/api/continue', {'run_id': 'old', 'extend_budgets': explicit,
                    'tokens': 100000, 'dollars': 10})
                self.assertEqual(status, 200, data)
                with patch.object(server.subprocess, 'run') as process:
                    process.return_value.returncode = 0
                    thread.call_args.kwargs['target']()
                    command = process.call_args.args[0]
                    self.assertEqual('--resume-token-limit' in command, explicit)
                    if explicit:
                        self.assertEqual(command[command.index('--resume-token-limit')+1], '100000')
