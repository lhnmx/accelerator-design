"""CLI reporting reads saved evidence without spending or replacing artifacts."""
from contextlib import redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from accelerator_design import cli
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.llm import BudgetTracker
from accelerator_design.core.records import digest, write_json
from accelerator_design.experiments import freeze_manifest, heldout
from accelerator_design.tools.evaluator import EvaluationConfig
from test_pipeline import FakeEvaluator, SequenceMethod


class ReportCLITests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        paths = []
        for index in range(2):
            evaluator = FakeEvaluator()
            tracker = BudgetTracker(10000, 1, (1, 1))
            if index == 1:
                evaluator.behavior[1] = {'status':'simulate_failed'}
                tracker.record('fixture', 'offline', 10, 5)
            controller = Controller(self.root/str(index), evaluator, SequenceMethod([2]),
                                    RunConfig('test', candidate_limit=1), tracker)
            controller.run()
            paths.append(controller.root/'run.json')
        self.manifest = freeze_manifest(self.root/'comparison', paths, [{'method':'sweep','length':16}]*2)
        self.outcomes = heldout(self.manifest, EvaluationConfig(), 9, FakeEvaluator)

    def invoke(self, *options):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = cli.main(['report', str(self.manifest.parent), *map(str,options)])
        return code, json.loads(stdout.getvalue())

    def test_report_preserves_failed_run_cost_and_denominator_without_execution(self):
        before = {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        with patch.object(cli, 'Evaluator') as evaluator, patch.object(cli, 'LLMService') as model, \
             patch.object(cli, 'ToolRunner') as runner:
            code, report = self.invoke()
        self.assertEqual(code, 0)  # Successful reporting, not a claim that every run passed.
        self.assertEqual(report['totals']['scheduled'], 2)
        self.assertEqual(report['totals']['heldout_valid'], 1)
        self.assertEqual(report['totals']['accounted_tokens'], 15)
        self.assertAlmostEqual(report['totals']['estimated_cost_usd'], .000015)
        evaluator.assert_not_called(); model.assert_not_called(); runner.assert_not_called()
        self.assertEqual(before, {p:p.read_bytes() for p in self.root.rglob('*') if p.is_file()})

    def test_partial_outcomes_are_reported_explicitly_without_dropping_scheduled_runs(self):
        data = json.loads(self.outcomes.read_text()); data['outcomes'].pop(); data['complete'] = False
        data.pop('digest'); data['digest'] = digest(data); write_json(self.outcomes, data)
        _, report = self.invoke()
        self.assertFalse(report['complete_heldout'])
        self.assertEqual(report['totals']['scheduled'], 2)
        self.assertEqual(report['totals']['accounted_tokens'], 15)

    def test_output_is_complete_json_and_never_replaces_existing_evidence(self):
        destination = self.root/'exports/summary.json'
        _, report = self.invoke('--output', destination)
        self.assertEqual(json.loads(destination.read_text()), report)
        for path in (destination, self.manifest, self.outcomes):
            with self.subTest(path=path.name):
                before = path.read_bytes()
                with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    self.invoke('--output', path)
                self.assertEqual(error.exception.code, 2)
                self.assertEqual(path.read_bytes(), before)

    def test_corrupted_evidence_returns_error_and_does_not_publish_a_summary(self):
        data = json.loads(self.outcomes.read_text()); data['outcomes'][0]['status'] = 'changed'
        write_json(self.outcomes, data)
        destination = self.root/'bad-summary.json'
        stderr = io.StringIO()
        with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
            self.invoke('--output', destination)
        self.assertEqual(error.exception.code, 2)
        self.assertIn('integrity', stderr.getvalue().lower())
        self.assertFalse(destination.exists())

    def test_malformed_json_structure_reports_a_cli_error_without_a_traceback(self):
        for value in ({}, [], None, {'runs':[]}):
            with self.subTest(value=value):
                self.manifest.write_text(json.dumps(value))
                stderr = io.StringIO()
                with redirect_stderr(stderr), self.assertRaises(SystemExit) as error:
                    self.invoke()
                self.assertEqual(error.exception.code, 2)
                self.assertIn('error:', stderr.getvalue())
                self.assertNotIn('Traceback', stderr.getvalue())
