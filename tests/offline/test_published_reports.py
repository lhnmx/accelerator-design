"""Recompute published tables from portable per-run records, without raw builds."""
from collections import Counter
import json
import math
from pathlib import Path
import statistics
import unittest


REPORTS = Path(__file__).resolve().parents[2]/'docs/experiments'


class PublishedReportTests(unittest.TestCase):
    def assert_stats(self, recorded, values):
        if not values:
            self.assertIsNone(recorded)
            return
        for key, expected in (('median',statistics.median(values)),
                              ('min',min(values)), ('max',max(values))):
            self.assertTrue(math.isclose(recorded[key],expected,rel_tol=1e-10,abs_tol=1e-10),
                            (key, recorded[key], expected))

    def check_group(self, group):
        runs, settings = group['runs'], group['settings']
        expected = {(method,length,repetition) for method in settings['methods']
                    for length in settings['lengths'] for repetition in range(settings['repetitions'])}
        actual = [(r['method'],r['length'],r['repetition']) for r in runs]
        self.assertEqual(len(actual),len(set(actual)))
        self.assertEqual(set(actual),expected)
        self.assertEqual(len({r['run'] for r in runs}),len(runs))
        verification = group['verification']
        scheduled = verification.get('scheduled',verification.get('planned'))
        valid_count = verification.get('heldout_valid',verification.get('heldout_passed'))
        self.assertEqual(scheduled,len(runs))
        # Older all-success exports lack individual feasibility/status fields.
        # Such records are usable only when their report explicitly says all pass.
        valid = []
        for run in runs:
            with self.subTest(run=run['run']):
                for field in ('selected_hash','selection_digest'):
                    self.assertRegex(run[field],r'^[0-9a-f]{64}$')
                if 'feasible' not in run:
                    self.assertEqual(valid_count,len(runs))
                if 'status' not in run:
                    self.assertEqual(verification.get('completed'),len(runs))
                if run.get('feasible',True) and run.get('heldout_simulation_status','pass') == 'pass':
                    valid.append(run)
                architecture = run['architecture']
                self.assertEqual(run['length'] % architecture['lanes'],0)
                self.assertEqual(run['latency'],run['length']//architecture['lanes'] + int(architecture['pipelined']))
                if 'logic_depth' in run:
                    self.assertEqual(run['effective_delay'],run['latency']*run['logic_depth'])
                for field in ('tokens','requests','attempts','duplicates','invalid_actions','invalid_outputs','diagnosis_errors'):
                    self.assertIs(type(run[field]),int)
                    self.assertGreaterEqual(run[field],0)
                self.assertTrue(math.isfinite(run['estimated_cost_usd']))
                self.assertGreaterEqual(run['estimated_cost_usd'],0)
                if run['method']=='sweep':
                    self.assertEqual((run['tokens'],run['requests'],run['estimated_cost_usd']),(0,0,0))
        self.assertEqual(len(valid),valid_count)
        self.assertEqual(sum(row['scheduled'] for row in group['rows']),len(runs))
        self.assertEqual(sum(row['heldout_valid'] for row in group['rows']),len(valid))
        identities = [(row['method'],row['length']) for row in group['rows']]
        self.assertEqual(len(identities),len(set(identities)))
        for row in group['rows']:
            key=(row['method'],row['length'])
            scheduled_runs=[r for r in runs if (r['method'],r['length'])==key]
            valid_runs=[r for r in valid if (r['method'],r['length'])==key]
            self.assertEqual(row['scheduled'],len(scheduled_runs))
            self.assertEqual(row['heldout_valid'],len(valid_runs))
            self.assertEqual(row['goal'],settings['goal'])
            self.assertEqual(row['run_statuses'],dict(Counter(r.get('status','completed') for r in scheduled_runs)))
            for field in ('tokens','estimated_cost_usd'):
                self.assert_stats(row[field],[r[field] for r in scheduled_runs])
            for field in ('latency','resources'):
                self.assert_stats(row[field],[r[field] for r in valid_runs])
            goal=settings['goal']
            objective=[r['latency']*r['resources'] if goal=='balanced'
                       else r[{'min-area':'resources','min-delay':'effective_delay','min-latency':'latency'}[goal]]
                       for r in valid_runs]
            self.assert_stats(row['objective'],objective)
        for field, total in group['totals'].items():
            self.assertAlmostEqual(sum(r[field] for r in runs),total,places=8)

    def test_all_committed_reports_reconcile_without_raw_artifacts(self):
        paths=sorted(REPORTS.glob('*.json'))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(report=path.name):
                data=json.loads(path.read_text())
                self.assertRegex(data['source_commit'],r'^[0-9a-f]{40}$')
                self.assertRegex(data['source_digest'],r'^[0-9a-f]{64}$')
                groups=data.get('goals',[data])
                for group in groups:
                    self.check_group(group)
                if 'goals' in data:
                    for field,total in data['totals'].items():
                        self.assertAlmostEqual(sum(g['totals'][field] for g in groups),total,places=8)
                    self.assertEqual(data['scheduled'],sum(len(g['runs']) for g in groups))
                    self.assertEqual(data['heldout_valid'],sum(g['verification']['heldout_valid'] for g in groups))
                    self.assertEqual(data['run_statuses'],dict(Counter(r['status'] for g in groups for r in g['runs'])))
