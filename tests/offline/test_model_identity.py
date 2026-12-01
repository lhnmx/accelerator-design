"""Requested aliases alone do not prove matched provider-reported models."""
import json
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from accelerator_design.cli import main

from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.records import digest, write_json
from accelerator_design.experiments import freeze_manifest, heldout, reported_model_identity, summarize
from accelerator_design.tools.evaluator import EvaluationConfig
from test_pipeline import FakeEvaluator, SequenceMethod


class ModelIdentityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def source(self, name, models):
        controller = Controller(self.root/name, FakeEvaluator(), SequenceMethod([2]),
                                RunConfig('test', method='four-agent', candidate_limit=1))
        controller.run()
        path = controller.root/'run.json'
        run = json.loads(path.read_text())
        run['inference_settings'] = {'provider':'openai','model':'same-requested-alias'}
        run['usage']['records'] = [{'usage_known':True, 'resolved_model':model} for model in models]
        run.pop('selection_digest')
        run['selection_digest'] = digest(run)
        write_json(path,run)
        return path

    def freeze(self, paths):
        return freeze_manifest(self.root/'report', paths, [{'method':'four-agent','length':16}]*len(paths))

    def test_same_requested_alias_cannot_hide_different_response_models(self):
        paths = [self.source('one',['snapshot-a']),self.source('two',['snapshot-b'])]
        with self.assertRaisesRegex(ValueError,'mixed-model'):
            self.freeze(paths)
        self.assertFalse((self.root/'report/selection_manifest.json').exists())
        self.assertFalse(any((path.parent/'continued-to.json').exists() for path in paths))

    def test_model_change_within_one_run_cannot_be_frozen(self):
        path = self.source('one',['snapshot-a','snapshot-b'])
        with self.assertRaisesRegex(ValueError,'mixed-model'):
            self.freeze([path])

    def test_cli_stops_before_another_run_after_model_identity_changes(self):
        outcomes = [{'usage':{'records':[{'usage_known':True,'resolved_model':model}]}}
                    for model in ('snapshot-a','snapshot-b')]
        with patch('accelerator_design.cli.execute_run',side_effect=outcomes) as execute, \
             patch('sys.stderr',new=io.StringIO()) as errors, self.assertRaises(SystemExit):
            main(['compare','--team','test','--output',str(self.root),'--methods','four-agent',
                '--lengths','16','--repetitions','3','--live','--provider','openai','--model','requested-alias',
                '--dollars-per-run','1','--total-dollar-limit','3',
                '--input-usd-per-million','1','--output-usd-per-million','1'])
        self.assertEqual(execute.call_count,2)
        self.assertIn('model identity changed',errors.getvalue())
        self.assertFalse(list(self.root.glob('**/selection_manifest.json')))
        self.assertFalse(list(self.root.glob('**/heldout.json')))

    def test_matching_response_models_are_reported_in_manifest_and_summary(self):
        paths = [self.source('one',['snapshot-a']*2),self.source('two',['snapshot-a'])]
        manifest = self.freeze(paths)
        expected = {'status':'verified','reported_model_ids':['snapshot-a'],
                    'requests':3,'returned_responses':3,'unidentified_responses':0}
        self.assertEqual(json.loads(manifest.read_text())['reported_model_identity'],expected)
        results = heldout(manifest,EvaluationConfig(),9,FakeEvaluator)
        self.assertEqual(summarize(manifest,results)['reported_model_identity'],expected)

    def test_legacy_response_without_identity_stays_unavailable(self):
        path = self.source('one',['snapshot-a',None])
        identity = json.loads(self.freeze([path]).read_text())['reported_model_identity']
        self.assertEqual(identity['status'],'unavailable')
        self.assertEqual(identity['unidentified_responses'],1)
        self.assertEqual(identity['reported_model_ids'],['snapshot-a'])

    def test_unknown_transport_and_no_inference_do_not_invent_model_ids(self):
        self.assertEqual(reported_model_identity([])['status'],'not_applicable')
        reservation = {'usage_known':False,'state':'unknown_usage_reservation_retained',
                       'model':'requested-alias'}
        unknown = reported_model_identity([reservation])
        self.assertEqual(unknown['status'],'unavailable')
        self.assertEqual(unknown['returned_responses'],0)
        self.assertEqual(unknown['reported_model_ids'],[])
        known = {'usage_known':True,'resolved_model':'snapshot-a'}
        summary = reported_model_identity([reservation,known])
        self.assertEqual(summary['status'],'verified')
        self.assertEqual(summary['requests'],2)
        self.assertEqual(summary['returned_responses'],1)
