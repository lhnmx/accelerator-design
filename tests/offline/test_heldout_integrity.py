"""A held-out summary must agree with its complete, identified evidence."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.records import digest, write_json
from accelerator_design.experiments import freeze_manifest, heldout, summarize
from accelerator_design.tools.evaluator import EvaluationConfig
from test_pipeline import FakeEvaluator, SequenceMethod


class HeldoutIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        paths = []
        for name in ('one','two'):
            controller = Controller(self.root/name, FakeEvaluator(), SequenceMethod([2]),
                                    RunConfig('test',candidate_limit=1))
            controller.run()
            paths.append(controller.root/'run.json')
        self.manifest = freeze_manifest(self.root/'report',paths,[{'method':'sweep','length':16}]*2)
        self.outcomes = heldout(self.manifest,EvaluationConfig(),9,FakeEvaluator)
        self.original = json.loads(self.outcomes.read_text())

    def save(self, value, *, resign=True):
        value = copy.deepcopy(value)
        if resign and 'digest' in value:
            value.pop('digest')
            value['digest'] = digest(value)
        write_json(self.outcomes,value)

    def test_claimed_pass_requires_matching_measured_evidence(self):
        mutations = [
            lambda d:d['outcomes'][0]['result'].update(status='simulate_failed'),
            lambda d:d['outcomes'][0]['result'].update(candidate_hash='0'*64),
            lambda d:d['outcomes'][0]['result'].update(latency=999),
            lambda d:d['outcomes'][0]['result'].update(tool_versions={'yosys':'changed'}),
            lambda d:d['outcomes'][0].update(length=64),
        ]
        for modify in mutations:
            with self.subTest(modify=mutations.index(modify)):
                value = copy.deepcopy(self.original); modify(value); self.save(value)
                with self.assertRaisesRegex(ValueError,'Held-out.*(identity|evidence)'):
                    summarize(self.manifest,self.outcomes)

    def test_complete_flag_cannot_hide_missing_or_extra_outcomes(self):
        for change in ('missing','extra'):
            with self.subTest(change=change):
                value = copy.deepcopy(self.original)
                if change=='missing':
                    value['outcomes'].pop()
                else:
                    extra = dict(value['outcomes'][0],run_id='not-scheduled')
                    value['outcomes'].append(extra)
                self.save(value)
                with self.assertRaisesRegex(ValueError,'Held-out outcome set'):
                    summarize(self.manifest,self.outcomes)

    def test_digest_detects_changed_outcome_content(self):
        self.assertIn('digest',self.original)
        value = copy.deepcopy(self.original)
        value['outcomes'][0]['status'] = 'simulate_failed'
        self.save(value,resign=False)
        with self.assertRaisesRegex(ValueError,'Held-out integrity'):
            summarize(self.manifest,self.outcomes)

    def test_evaluator_identity_mismatch_is_recorded_as_a_failed_outcome(self):
        root = self.root/'bad-evaluator'
        controller = Controller(root/'run',FakeEvaluator(),SequenceMethod([2]),RunConfig('test',candidate_limit=1))
        controller.run()
        manifest = freeze_manifest(root/'report',[controller.root/'run.json'],[{'method':'sweep','length':16}])
        def wrong_candidate(*args):
            evaluator = FakeEvaluator(*args)
            evaluator.behavior[2] = {'candidate_hash':'0'*64}
            return evaluator
        output = heldout(manifest,EvaluationConfig(),10,wrong_candidate)
        outcome = json.loads(output.read_text())['outcomes'][0]
        self.assertEqual(outcome['status'],'heldout_error')
        self.assertIn('measured evidence',outcome['error'])
        self.assertEqual(summarize(manifest,output)['rows'][0]['heldout_valid'],0)

    def test_intact_partial_outcomes_keep_the_full_scheduled_denominator(self):
        value = copy.deepcopy(self.original)
        value['outcomes'].pop(); value['complete'] = False
        self.save(value)
        report = summarize(self.manifest,self.outcomes)
        self.assertFalse(report['complete_heldout'])
        self.assertEqual(report['rows'][0]['scheduled'],2)
        self.assertEqual(report['rows'][0]['heldout_valid'],1)
        self.assertEqual(report['heldout_integrity'],'verified')

    def test_legacy_outcomes_are_explicitly_unverified_by_digest(self):
        manifest = json.loads(self.manifest.read_text())
        manifest.pop('heldout_schema'); manifest.pop('digest')
        manifest['digest'] = digest(manifest)
        write_json(self.manifest,manifest)
        value = copy.deepcopy(self.original)
        value.pop('digest',None); value.pop('schema',None)
        value['manifest_digest'] = manifest['digest']
        self.save(value,resign=False)
        report = summarize(self.manifest,self.outcomes)
        self.assertEqual(report['heldout_integrity'],'legacy_unverified')
        self.assertEqual(report['rows'][0]['heldout_valid'],2)

    def test_new_manifest_rejects_removed_integrity_metadata(self):
        value = copy.deepcopy(self.original)
        value.pop('digest'); value.pop('schema')
        self.save(value,resign=False)
        with self.assertRaisesRegex(ValueError,'Held-out integrity'):
            summarize(self.manifest,self.outcomes)
