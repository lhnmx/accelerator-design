"""HTTP handler tests without binding ports or launching subprocesses."""
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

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
