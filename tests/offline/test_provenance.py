"""Source drift cannot silently change an experiment or a continued session."""
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from accelerator_design import cli
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.provenance import implementation_identity
from accelerator_design.core.records import digest, write_json
from accelerator_design.core.sessions import load_previous
from accelerator_design.experiments import freeze_manifest
from test_pipeline import FakeEvaluator, SequenceMethod


def changed(identity):
    identity = copy.deepcopy(identity)
    identity['files']['core/controller.py'] = 'a'*64
    identity.pop('digest')
    identity['digest'] = digest(identity)
    return identity


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def source(self, name):
        controller = Controller(self.root/name, FakeEvaluator(), SequenceMethod([2]),
                                RunConfig('test', candidate_limit=1))
        controller.data['cli_arguments'] = {'command': 'run'}
        controller.run()
        return self.root/name/'run.json'

    def rewrite(self, path, modify):
        run = json.loads(path.read_text())
        modify(run)
        run.pop('selection_digest')
        run['selection_digest'] = digest(run)
        write_json(path, run)

    def test_identity_is_path_independent_and_excludes_credentials_and_artifacts(self):
        for name in ('a', 'b'):
            root = self.root/name; root.mkdir()
            (root/'module.py').write_text('x = 1\n')
            (root/'.env').write_text('DO_NOT_READ=fixture\n')
            (root/'output.json').write_text('{}')
        first = implementation_identity(self.root/'a')
        self.assertEqual(first, implementation_identity(self.root/'b'))
        self.assertEqual(set(first['files']), {'module.py'})
        (self.root/'b/module.py').write_text('x = 2\n')
        self.assertNotEqual(first['digest'], implementation_identity(self.root/'b')['digest'])

    def test_mixed_controller_sources_are_rejected_before_claims(self):
        paths = [self.source('one'), self.source('two')]
        self.rewrite(paths[1], lambda run: run.update(implementation=changed(run['implementation'])))
        with self.assertRaisesRegex(ValueError, 'implementations.*must match'):
            freeze_manifest(self.root/'report', paths, [{'method':'sweep','length':16}]*2)
        self.assertFalse(any(p.parent.joinpath('continued-to.json').exists() for p in paths))
        self.assertFalse((self.root/'report/selection_manifest.json').exists())

    def test_mixed_known_and_legacy_implementations_are_rejected(self):
        paths = [self.source('one'), self.source('two')]
        self.rewrite(paths[0], lambda run: run.pop('implementation'))
        with self.assertRaisesRegex(ValueError, 'implementations.*must match'):
            freeze_manifest(self.root/'report', paths, [{'method':'sweep','length':16}]*2)

    def test_legacy_manifest_does_not_claim_source_verification(self):
        path = self.source('legacy')
        self.rewrite(path, lambda run: run.pop('implementation'))
        previous = load_previous(path)
        controller = Controller(self.root/'continued', FakeEvaluator(), SequenceMethod([4]),
            RunConfig('test', candidate_limit=2), previous=previous)
        run = controller.run()
        self.assertIsNone(run['implementation'])
        self.assertEqual(run['segment_implementation'], implementation_identity())
        manifest = freeze_manifest(self.root/'report', [controller.root/'run.json'],
                                   [{'method':'sweep','length':16}])
        self.assertFalse(json.loads(manifest.read_text())['implementation_verified'])

    def test_corrupt_identity_cannot_be_frozen_even_when_outer_run_is_resigned(self):
        path = self.source('corrupt')
        self.rewrite(path, lambda run: run['implementation']['files'].update({'core/controller.py':'changed'}))
        with self.assertRaisesRegex(ValueError, 'identity integrity'):
            freeze_manifest(self.root/'report', [path], [{'method':'sweep','length':16}])

    def test_continuation_drift_rejected_before_claim_or_evaluation(self):
        path = self.source('one')
        before = path.read_bytes()
        different = changed(implementation_identity())
        with patch('accelerator_design.core.sessions.implementation_identity', return_value=different), \
             patch('accelerator_design.cli.execute_run') as execute, \
             patch('sys.stderr', new=io.StringIO()) as error, self.assertRaises(SystemExit):
            cli.main(['run','--team','test','--output',str(self.root),'--resume',str(path),'--run-id','two'])
        self.assertIn('implementation changed', error.getvalue())
        execute.assert_not_called()
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((path.parent/'continued-to.json').exists())

    def test_drift_between_comparison_runs_stops_before_second_evaluator(self):
        identity = implementation_identity()
        current = [identity]
        execute = cli.execute_run
        def run_then_change(*args, **kwargs):
            result = execute(*args, **kwargs)
            current[0] = changed(identity)
            return result
        with patch('accelerator_design.cli.implementation_identity', side_effect=lambda: current[0]), \
             patch('accelerator_design.cli.execute_run', side_effect=run_then_change), \
             patch('accelerator_design.cli.Evaluator', side_effect=FakeEvaluator) as evaluator, \
             patch('sys.stderr', new=io.StringIO()) as error, self.assertRaises(SystemExit):
            cli.main(['compare','--team','test','--output',str(self.root),'--methods','sweep',
                      '--lengths','16','--repetitions','2','--candidates','1'])
        self.assertIn('Implementation changed during comparison', error.getvalue())
        self.assertEqual(evaluator.call_count, 1)
        plans = list(self.root.glob('**/plan.json'))
        self.assertEqual(len(plans), 1)
        self.assertEqual(json.loads(plans[0].read_text())['implementation'], identity)
        self.assertEqual(len(list(self.root.glob('**/run.json'))), 1)
        self.assertFalse(list(self.root.glob('**/heldout.json')))
