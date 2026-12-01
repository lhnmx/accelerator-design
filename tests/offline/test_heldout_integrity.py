"""A held-out summary must agree with its complete, identified evidence."""
import copy
import json
from dataclasses import asdict, replace
from pathlib import Path
import tempfile
import unittest

from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.records import digest, write_json
from accelerator_design.experiments import freeze_manifest, heldout, summarize
from accelerator_design.tools.evaluator import EvaluationConfig
from test_pipeline import FakeEvaluator, SequenceMethod


class SettingsEvaluator(FakeEvaluator):
    """Offline evidence metadata fixture; no claim of hardware execution."""
    def evaluate(self, *args, **kwargs):
        result = super().evaluate(*args, **kwargs)
        result.update(evaluation_settings=asdict(self.config), length=self.config.length,
                      suite_hash=digest({'fake_suite': self.config.seed}))
        return result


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

    def test_internally_signed_reports_cannot_pool_different_goals_or_constraints(self):
        original_manifest = json.loads(self.manifest.read_text())
        source = Path(original_manifest['runs'][0]['run'])
        original_run = json.loads(source.read_text())
        for key, replacement in (('goal','min-area'), ('alpha',2),
                                  ('target_latency',8), ('target_area',300)):
            with self.subTest(field=key):
                run = copy.deepcopy(original_run)
                run['config'][key] = replacement
                run.pop('selection_digest'); run['selection_digest'] = digest(run)
                write_json(source,run)
                manifest = copy.deepcopy(original_manifest)
                manifest['runs'][0]['selection_digest'] = run['selection_digest']
                manifest.pop('digest'); manifest['digest'] = digest(manifest)
                write_json(self.manifest,manifest)
                outcomes = copy.deepcopy(self.original)
                outcomes['manifest_digest'] = manifest['digest']; self.save(outcomes)
                with self.assertRaisesRegex(ValueError,'goals and constraints differ'):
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

    def settings_manifest(self, name='settings'):
        root = self.root/name
        evaluator = SettingsEvaluator()
        controller = Controller(root/'run', evaluator, SequenceMethod([2]),
                                RunConfig('test', candidate_limit=1))
        controller.data['evaluation_settings'] = asdict(evaluator.config)
        controller.run()
        return freeze_manifest(root/'report', [controller.root/'run.json'],
                               [{'method': 'sweep', 'length': 16}])

    def test_reused_seed_and_changed_test_settings_rejected_before_evaluation(self):
        for name, config, seed in [('seed', EvaluationConfig(), 2026),
                                   ('cases', EvaluationConfig(random_cases=1), 9),
                                   ('cycles', EvaluationConfig(cycle_limit=10), 9)]:
            with self.subTest(case=name):
                manifest = self.settings_manifest(name)
                calls = []
                def evaluator(*args):
                    calls.append(args)
                    return SettingsEvaluator(*args)
                with self.assertRaisesRegex(ValueError, 'Held-out.*(seed|settings)'):
                    heldout(manifest, config, seed, evaluator)
                self.assertEqual(calls, [])
                self.assertFalse((manifest.parent/'heldout.json').exists())
                output = heldout(manifest, EvaluationConfig(), 9, SettingsEvaluator)
                self.assertTrue(summarize(manifest, output)['complete_heldout'])

    def test_summary_checks_measured_test_settings_and_interval(self):
        manifest = self.settings_manifest()
        output = heldout(manifest, EvaluationConfig(), 9, SettingsEvaluator)
        original = json.loads(output.read_text())
        for field, value in [('interval', 100), ('length', 64),
                             ('evaluation_settings', None),
                             ('evaluation_settings', asdict(replace(EvaluationConfig(), seed=2026)))]:
            with self.subTest(field=field):
                changed = copy.deepcopy(original)
                changed['outcomes'][0]['result'][field] = value
                changed.pop('digest'); changed['digest'] = digest(changed)
                write_json(output, changed)
                with self.assertRaisesRegex(ValueError, 'Held-out.*(evidence|settings)'):
                    summarize(manifest, output)

    def test_legacy_missing_measured_settings_remain_explicitly_unverified(self):
        manifest = self.settings_manifest()
        output = heldout(manifest, EvaluationConfig(), 9, SettingsEvaluator)
        value = json.loads(manifest.read_text())
        value.pop('heldout_schema'); value.pop('digest'); value['digest'] = digest(value)
        write_json(manifest, value)
        outcomes = json.loads(output.read_text())
        outcomes.pop('schema'); outcomes.pop('digest')
        outcomes['manifest_digest'] = value['digest']
        outcomes['outcomes'][0]['result'].pop('evaluation_settings')
        write_json(output, outcomes)
        report = summarize(manifest, output)
        self.assertEqual(report['rows'][0]['heldout_valid'], 1)
        self.assertFalse(report['heldout_settings_verified'])
