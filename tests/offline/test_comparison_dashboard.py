"""Comparison browsing must validate evidence without scheduling any work."""
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import quote
from unittest.mock import patch

from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.llm import BudgetTracker
from accelerator_design.core.records import digest, write_json
from accelerator_design.experiments import freeze_manifest, heldout
from accelerator_design.tools.evaluator import EvaluationConfig
from test_dashboard import server
from test_pipeline import FakeEvaluator, SequenceMethod


class ComparisonDashboardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def request(self, path):
        handler = object.__new__(server.create_handler(self.root))
        handler.path = path
        result = []
        handler.send_json = lambda data, status=200: result.append((status, data))
        handler.do_GET()
        return result[0]

    def comparison(self, name='one', *, evaluate=True, failed=False, report_at_root=False):
        paths = []
        for index in range(2):
            evaluator = FakeEvaluator()
            tracker = BudgetTracker(10000, 1, (1, 1))
            if failed and index == 1:
                evaluator.behavior[1] = {'status': 'simulate_failed'}
                tracker.record('fixture', 'test', 10, 5)
            controller = Controller(self.root/name/f'run-{index}', evaluator, SequenceMethod([2]),
                                    RunConfig('test', candidate_limit=1), tracker)
            controller.run()
            paths.append(controller.root/'run.json')
        manifest = freeze_manifest(self.root if report_at_root else self.root/name/'report',
                                   paths, [{'method': 'sweep', 'length': 16}]*2)
        output = heldout(manifest, EvaluationConfig(), 9, FakeEvaluator) if evaluate else None
        return manifest, output, paths

    def endpoint(self, manifest):
        return '/api/comparison?id=' + quote(manifest.parent.relative_to(self.root).as_posix(), safe='')

    def test_full_denominator_and_failed_run_cost_survive_read_only_browsing(self):
        manifest, output, paths = self.comparison(failed=True)
        before = {p: p.read_bytes() for p in (manifest, output, *paths)}
        with patch.object(server.subprocess, 'run') as execute, patch.object(server.threading, 'Thread') as thread:
            status, report = self.request(self.endpoint(manifest))
        self.assertEqual(status, 200)
        self.assertEqual(report['totals']['scheduled'], 2)
        self.assertEqual(report['totals']['heldout_valid'], 1)
        self.assertEqual(report['totals']['accounted_tokens'], 15)
        self.assertAlmostEqual(report['totals']['estimated_cost_usd'], 0.000015)
        self.assertEqual(report['totals']['requests'], 1)
        self.assertEqual(report['totals']['run_statuses'], {'completed': 1, 'setup_failed': 1})
        self.assertEqual(report['rows'][0]['constraints'], {
            'alpha':4.0, 'target_latency':None, 'target_area':None})
        execute.assert_not_called(); thread.assert_not_called()
        for path, raw in before.items():
            self.assertEqual(path.read_bytes(), raw)

    def test_scoped_ids_distinguish_reports_with_the_same_folder_name(self):
        first, _, _ = self.comparison('first')
        second, _, _ = self.comparison('second', evaluate=False)
        status, data = self.request('/api/comparisons')
        self.assertEqual(status, 200)
        self.assertEqual({x['comparison_id'] for x in data['comparisons']}, {'first/report', 'second/report'})
        self.assertTrue(all('path' not in x for x in data['comparisons']))
        self.assertEqual(self.request(self.endpoint(first))[0], 200)
        self.assertEqual(self.request(self.endpoint(second))[0], 409)
        self.assertEqual(self.request('/api/comparison?id=%2e%2e')[0], 404)

    def test_dashboard_can_point_directly_at_an_experiment_directory(self):
        manifest, _, _ = self.comparison(report_at_root=True)
        self.assertEqual(self.request('/api/comparisons')[1]['comparisons'][0]['comparison_id'], '.')
        status, report = self.request(self.endpoint(manifest))
        self.assertEqual(status, 200)
        self.assertEqual(report['totals']['heldout_valid'], 2)

    def test_partial_report_keeps_missing_outcomes_in_the_denominator(self):
        manifest, output, _ = self.comparison()
        data = json.loads(output.read_text())
        data['outcomes'].pop(); data['complete'] = False
        data.pop('digest'); data['digest'] = digest(data)
        write_json(output, data)
        status, report = self.request(self.endpoint(manifest))
        self.assertEqual(status, 200)
        self.assertFalse(report['complete_heldout'])
        self.assertEqual(report['totals']['scheduled'], 2)
        self.assertEqual(report['totals']['heldout_valid'], 1)

    def test_changed_evidence_returns_an_error_instead_of_metrics(self):
        manifest, output, _ = self.comparison()
        data = json.loads(output.read_text()); data['outcomes'][0]['status'] = 'changed'
        write_json(output, data)
        status, report = self.request(self.endpoint(manifest))
        self.assertEqual(status, 422)
        self.assertIn('Cannot verify comparison', report['error'])
        self.assertNotIn('rows', report)

    def test_published_results_work_without_build_artifacts_or_reverification(self):
        status, listing = self.request('/api/published-comparisons')
        self.assertEqual(status, 200)
        identity = '2026-12-01-min-cycles'
        self.assertIn({'comparison_id': identity}, listing['comparisons'])
        with patch.object(server, 'summarize') as verify, patch.object(server.subprocess, 'run') as execute:
            status, report = self.request('/api/published-comparison?id=' + identity)
        self.assertEqual(status, 200)
        self.assertEqual(report['evidence_source'], 'published_summary')
        self.assertIsNone(report['complete_heldout'])
        self.assertNotIn('heldout_integrity', report)
        self.assertNotIn('heldout_settings_verified', report)
        self.assertEqual(report['totals']['scheduled'], 45)
        self.assertEqual(report['totals']['heldout_valid'], 45)
        self.assertEqual(report['totals']['accounted_tokens'], 3830905)
        self.assertAlmostEqual(report['totals']['estimated_cost_usd'], 11.2541875)
        self.assertEqual(report['totals']['run_statuses'], {'completed': 45})
        self.assertTrue(all(row['constraints']=={'alpha':4.0,'target_latency':None,'target_area':None}
                            for row in report['rows']))
        self.assertEqual(list(self.root.iterdir()), [])
        verify.assert_not_called(); execute.assert_not_called()

    def test_published_lookup_rejects_paths_symlinks_and_unsupported_schema(self):
        published = self.root/'published'; published.mkdir()
        (published/'bad.json').write_text('{"schema":999}')
        outside = self.root/'outside.json'; outside.write_text('{"private":"not a report"}')
        (published/'escape.json').symlink_to(outside)
        with patch.object(server, 'PUBLISHED_DIR', published):
            self.assertEqual(self.request('/api/published-comparison?id=..%2Foutside')[0], 404)
            self.assertEqual(self.request('/api/published-comparison?id=escape')[0], 404)
            self.assertEqual(self.request('/api/published-comparison?id=bad')[0], 422)
            self.assertEqual(self.request('/api/published-comparisons')[1], {
                'comparisons': [{'comparison_id': 'bad'}]})

    def test_published_goal_groups_preserve_failed_run_denominator(self):
        published = self.root/'published'; published.mkdir()
        row = {'scheduled':3, 'heldout_valid':2, 'run_statuses':{'completed':2, 'run_failed':1}}
        identity = {'status':'verified', 'reported_model_ids':['snapshot']}
        write_json(published/'goals.json', {'schema':1, 'source_commit':'fixture',
            'goals':[{'rows':[row], 'reported_model_identity':identity,
                      'settings':{'alpha':4,'target_latency':4,'target_area':800}}]*2,
            'totals':{'tokens':1000, 'estimated_cost_usd':0.5, 'requests':10}})
        with patch.object(server, 'PUBLISHED_DIR', published):
            status, report = self.request('/api/published-comparison?id=goals')
        self.assertEqual(status, 200)
        self.assertEqual(report['totals']['scheduled'], 6)
        self.assertEqual(report['totals']['heldout_valid'], 4)
        self.assertEqual(report['totals']['run_statuses'], {'completed':4,'run_failed':2})
        self.assertEqual(report['totals']['estimated_cost_usd'], 0.5)
        self.assertEqual(len(report['rows']), 2)
        self.assertEqual(report['rows'][0]['constraints'], {
            'alpha':4,'target_latency':4,'target_area':800})

    def test_published_model_identity_distinguishes_no_requests_from_missing_evidence(self):
        no_model = {'status':'not_applicable', 'reported_model_ids':[]}
        verified = {'status':'verified', 'reported_model_ids':['snapshot']}
        missing = {'status':'unavailable', 'reported_model_ids':[]}
        other = {'status':'verified', 'reported_model_ids':['other-snapshot']}
        cases = [([no_model], 'not_applicable'), ([no_model, verified], 'verified'),
                 ([verified, missing], 'unavailable'), ([verified, other], 'mixed')]
        for identities, expected in cases:
            with self.subTest(expected=expected):
                path = self.root/'report.json'
                write_json(path, {'schema':1, 'source_commit':'fixture',
                    'goals':[{'rows':[], 'reported_model_identity':i} for i in identities],
                    'totals':{'tokens':0, 'estimated_cost_usd':0, 'requests':0}})
                report = server.published_summary(path)
                self.assertEqual(report['reported_model_identity']['status'], expected)
