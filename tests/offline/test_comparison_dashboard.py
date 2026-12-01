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
