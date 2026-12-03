"""Dashboard ownership survives server death without guessing worker PIDs."""
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from accelerator_design.core.control import acquire_dashboard_worker, dashboard_state_lock
from accelerator_design.core.records import write_json
from test_dashboard import server


CHILD = '''
import os,sys,time
from pathlib import Path
from accelerator_design.core.controller import Controller,RunConfig
from accelerator_design.core.control import requested_control
from test_pipeline import FakeEvaluator,SequenceMethod
root=Path(sys.argv[1]); deadline=time.monotonic()+15
while not (root/'initialize').exists():
    if time.monotonic()>deadline: os._exit(80)
    time.sleep(.01)
method=SequenceMethod([2])
def final_role(state):
    (root/'ready').touch()
    while not requested_control(root/'live-run/recovered'):
        if (root/'crash').exists(): os._exit(42)
        if time.monotonic()>deadline: os._exit(81)
        time.sleep(.01)
    return {'interpretation':'response preserved'}
method.interpret=final_role
controller=Controller(root/'live-run/recovered',FakeEvaluator(),method,
                      RunConfig('live-run',candidate_limit=1))
controller.run()
'''

PARENT = '''
import os,sys,subprocess
from pathlib import Path
from accelerator_design.core.control import acquire_dashboard_worker,dashboard_state_lock
from accelerator_design.core.records import write_json
root=Path(sys.argv[1]); root.mkdir(exist_ok=True)
with dashboard_state_lock(root):
    lease=acquire_dashboard_worker(root)
    assert lease is not None
    write_json(root/'.dashboard-active.json',{'schema':1,'run_id':'recovered','record_id':'live-run/recovered'})
    child=subprocess.Popen([sys.executable,'-c',sys.argv[2],str(root)],
        pass_fds=(lease.fileno(),),start_new_session=True,
        stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    write_json(root/'child.json',{'pid':child.pid})
os._exit(23)
'''


class DashboardRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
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
        (handler.do_GET if get else handler.do_POST)()
        return result[0]

    def wait_for(self, predicate):
        deadline = time.monotonic() + 8
        while not predicate():
            if time.monotonic() > deadline:
                self.fail('Worker did not reach the expected boundary')
            time.sleep(.01)

    def start_orphan(self):
        repo = Path(__file__).resolve().parents[2]
        env = {k:v for k,v in os.environ.items() if k != 'OPENAI_API_KEY'}
        env['PYTHONPATH'] = os.pathsep.join((str(repo/'src'), str(repo/'tests/offline')))
        parent = subprocess.run([sys.executable, '-c', PARENT, str(self.root), CHILD],
            env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=8)
        self.assertEqual(parent.returncode, 23, parent.stderr)
        pid = json.loads((self.root/'child.json').read_text())['pid']
        def cleanup():
            lease = acquire_dashboard_worker(self.root)
            if lease is None:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                lease.close()
        self.addCleanup(cleanup)
        self.assertIsNone(acquire_dashboard_worker(self.root))

    def test_restart_recovers_initializing_worker_and_final_pause(self):
        self.start_orphan()
        code, status = self.request('/api/status', get=True)
        self.assertEqual(code, 200)
        self.assertTrue(status['running'])
        self.assertEqual(status['record_id'], 'live-run/recovered')
        self.assertEqual(self.request('/api/pause')[0], 409)
        with patch.object(server.threading, 'Thread') as thread:
            self.assertEqual(self.request('/api/start-run', {'method':'sweep'})[0], 409)
            thread.assert_not_called()
        (self.root/'initialize').touch()
        self.wait_for(lambda: (self.root/'ready').exists())
        self.assertEqual(self.request('/api/pause')[0], 200)
        self.wait_for(lambda: not self.request('/api/status', get=True)[1]['running'])
        status = self.request('/api/status', get=True)[1]
        self.assertEqual(status['status'], 'paused')
        run = json.loads((self.root/'live-run/recovered/run.json').read_text())
        self.assertEqual(run['attempts'][0]['benchmarker']['interpretation'], 'response preserved')
        self.assertFalse((self.root/'live-run/recovered/worker-exit.json').exists())

    def test_orphan_worker_crash_marks_history_interrupted_without_rewriting_checkpoint(self):
        self.start_orphan()
        (self.root/'initialize').touch()
        self.wait_for(lambda: (self.root/'ready').exists())
        path = self.root/'live-run/recovered/run.json'
        original = path.read_bytes()
        (self.root/'crash').touch()
        self.wait_for(lambda: not self.request('/api/status', get=True)[1]['running'])
        status = self.request('/api/status', get=True)[1]
        self.assertEqual(status['status'], 'interrupted')
        self.assertIn('exit code unavailable', status['error'])
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.request('/api/runs/live-run%2Frecovered', get=True)[1]['status'], 'interrupted')
        self.assertEqual(self.request('/api/stop')[0], 409)

    def test_corrupt_runtime_identity_blocks_launch_and_controls(self):
        for identity in ('../escape', '/tmp/escape'):
            with self.subTest(identity=identity):
                write_json(self.root/'.dashboard-active.json', {
                    'schema':1, 'run_id':'escape', 'record_id':identity})
                status = self.request('/api/status', get=True)[1]
                self.assertTrue(status['running'])
                self.assertIn('Cannot verify active worker', status['error'])
                with patch.object(server.threading, 'Thread') as thread:
                    self.assertEqual(self.request('/api/start-run', {'method':'sweep'})[0], 400)
                    self.assertEqual(self.request('/api/stop')[0], 400)
                    thread.assert_not_called()

    def test_second_server_cannot_claim_a_worker_between_status_and_launch(self):
        original = server.refresh_active_status
        leases = []
        def competing_launch(root):
            original(root)
            with dashboard_state_lock(root):
                leases.append(acquire_dashboard_worker(root))
                write_json(root/'.dashboard-active.json', {
                    'schema':1,'run_id':'competitor','record_id':'live-run/competitor'})
        try:
            with patch.object(server, 'refresh_active_status', side_effect=competing_launch), \
                 patch.object(server.threading, 'Thread') as thread:
                self.assertEqual(self.request('/api/start-run', {'method':'sweep'})[0], 409)
                thread.assert_not_called()
        finally:
            for lease in leases:
                lease.close()
