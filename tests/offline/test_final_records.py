"""Final records become visible only with their complete integrity digest."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.records import write_json
from accelerator_design.core.sessions import load_previous
from accelerator_design.experiments import verify_run
from test_pipeline import FakeEvaluator, SequenceMethod


class FinalRecordTests(unittest.TestCase):
    def test_exit_immediately_after_first_final_publication_leaves_a_valid_record(self):
        script = '''
import os,sys
from pathlib import Path
from unittest.mock import patch
from accelerator_design.core.controller import Controller,RunConfig
from accelerator_design.core.records import write_json
from test_pipeline import FakeEvaluator,SequenceMethod
controller=Controller(Path(sys.argv[1]),FakeEvaluator(),SequenceMethod([2]),RunConfig('test',candidate_limit=1))
controller.data['cli_arguments']={'command':'run'}
def publish_then_exit(path,value):
    write_json(path,value)
    if value.get('frozen_at'): os._exit(31)
with patch('accelerator_design.core.controller.write_json',side_effect=publish_then_exit):
    controller.run()
'''
        repo = Path(__file__).resolve().parents[2]
        env = {k:v for k,v in os.environ.items() if k != 'OPENAI_API_KEY'}
        env['PYTHONPATH'] = os.pathsep.join((str(repo/'src'), str(repo/'tests/offline')))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'
            child = subprocess.run([sys.executable, '-c', script, str(root)], env=env,
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
            self.assertEqual(child.returncode, 31, child.stderr)
            record = json.loads((root/'run.json').read_text())
            verify_run(record)
            self.assertEqual(record['status'], 'completed')
            self.assertEqual(load_previous(root/'run.json')['selected']['latency'], 8)

    def test_failed_final_publication_does_not_leave_an_unsigned_final_record(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'
            controller = Controller(root, FakeEvaluator(), SequenceMethod([2]), RunConfig('test',candidate_limit=1))
            def reject_final(path, value):
                if value.get('frozen_at'):
                    raise OSError('injected final publication failure')
                write_json(path, value)
            with patch('accelerator_design.core.controller.write_json', side_effect=reject_final):
                with self.assertRaisesRegex(OSError, 'final publication failure'):
                    controller.run()
            checkpoint = json.loads((root/'run.json').read_text())
            self.assertNotIn('frozen_at', checkpoint)
            self.assertNotIn('selection_digest', checkpoint)
            self.assertEqual(checkpoint['selected']['latency'], 8)

    def test_a_later_checkpoint_cannot_rewrite_a_finalized_record(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'run'
            controller = Controller(root, FakeEvaluator(), SequenceMethod([2]), RunConfig('test',candidate_limit=1))
            controller.run()
            before = (root/'run.json').read_bytes()
            controller.data['phase'] = 'accidental later mutation'
            with self.assertRaisesRegex(ValueError, 'finalized'):
                controller.checkpoint()
            self.assertEqual((root/'run.json').read_bytes(), before)
