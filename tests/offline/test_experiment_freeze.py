"""Selection freezes and continuation claims must hold across directories and races."""
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.records import write_json_exclusive
from accelerator_design.core.sessions import load_previous
from accelerator_design.experiments import freeze_manifest, heldout, protect_frozen_runs
from accelerator_design.tools.evaluator import EvaluationConfig
from test_pipeline import FakeEvaluator, SequenceMethod


class ExperimentFreezeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def source(self, name='one'):
        root = self.root/'sessions'/name
        controller = Controller(root, FakeEvaluator(), SequenceMethod([2]),
                                RunConfig('test', candidate_limit=1))
        controller.data['cli_arguments'] = {'command': 'run'}
        controller.run()
        return root/'run.json'

    def freeze(self, *paths):
        return freeze_manifest(self.root/'reports', paths, [{'method': 'sweep', 'length': 16}]*len(paths))

    def test_external_freeze_blocks_continuation_without_rewriting_run(self):
        path = self.source()
        before = path.read_bytes()
        load_previous(path)
        manifest = self.freeze(path)
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaisesRegex(ValueError, 'frozen for held-out'):
            load_previous(path)
        with self.assertRaises(FileExistsError):
            write_json_exclusive(path.parent/'continued-to.json', {'run': 'child'})
        claim = json.loads((path.parent/'continued-to.json').read_text())
        self.assertEqual(claim['manifest'], str(manifest.resolve()))
        self.assertEqual(claim['kind'], 'selection_freeze')

    def test_partial_freeze_conflict_releases_only_its_own_claims(self):
        first, second = self.source('a'), self.source('z')
        other = second.parent/'continued-to.json'
        write_json_exclusive(other, {'run': 'existing-child'})
        before = other.read_bytes()
        with self.assertRaisesRegex(ValueError, 'already continued'):
            self.freeze(first, second)
        self.assertFalse((first.parent/'continued-to.json').exists())
        self.assertEqual(other.read_bytes(), before)
        self.assertFalse((self.root/'reports/selection_manifest.json').exists())
        load_previous(first)

    def test_failed_manifest_publication_releases_unused_claims(self):
        path = self.source()
        def fail_manifest(target, value):
            if Path(target).name == 'selection_manifest.json':
                raise OSError('injected publication failure')
            write_json_exclusive(target, value)
        with patch('accelerator_design.experiments.write_json_exclusive', side_effect=fail_manifest):
            with self.assertRaisesRegex(OSError, 'publication failure'):
                self.freeze(path)
        self.assertFalse((path.parent/'continued-to.json').exists())
        load_previous(path)

    def test_another_experiment_cannot_reuse_the_selection(self):
        path = self.source()
        manifest = self.freeze(path)
        before = manifest.read_bytes()
        with self.assertRaisesRegex(ValueError, 'another experiment'):
            freeze_manifest(self.root/'other-report', [path], [{'method': 'sweep', 'length': 16}])
        self.assertEqual(manifest.read_bytes(), before)

    def test_interruption_after_manifest_publication_preserves_claims(self):
        path = self.source()
        def interrupted_publish(target, value):
            write_json_exclusive(target, value)
            if Path(target).name == 'selection_manifest.json':
                raise KeyboardInterrupt
        with patch('accelerator_design.experiments.write_json_exclusive', side_effect=interrupted_publish):
            with self.assertRaises(KeyboardInterrupt):
                self.freeze(path)
        self.assertTrue((self.root/'reports/selection_manifest.json').exists())
        with self.assertRaisesRegex(ValueError, 'frozen for held-out'):
            load_previous(path)

    def test_existing_heldout_manifest_can_be_protected_without_rerun(self):
        path = self.source()
        manifest = self.freeze(path)
        outcomes = heldout(manifest, EvaluationConfig(), 9, FakeEvaluator)
        (path.parent/'continued-to.json').unlink()  # Reproduce a legacy external manifest.
        before = {p: p.read_bytes() for p in (path, manifest, outcomes)}
        protect_frozen_runs(manifest)
        protect_frozen_runs(manifest)  # Idempotent protection, never evaluation.
        for p, data in before.items():
            self.assertEqual(p.read_bytes(), data)
        with self.assertRaisesRegex(ValueError, 'frozen for held-out'):
            load_previous(path)

    def test_interruption_in_first_evaluation_prevents_retry(self):
        manifest = self.freeze(self.source())
        def interrupted(*args):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            heldout(manifest, EvaluationConfig(), 9, interrupted)
        data = json.loads((manifest.parent/'heldout.json').read_text())
        self.assertFalse(data['complete'])
        self.assertEqual(data['outcomes'], [])
        with self.assertRaisesRegex(ValueError, 'no adaptive reruns'):
            heldout(manifest, EvaluationConfig(), 10, FakeEvaluator)

    def test_concurrent_heldout_call_never_starts_a_second_evaluator(self):
        manifest = self.freeze(self.source())
        entered, release = threading.Event(), threading.Event()
        calls = []
        def slow_evaluator(*args):
            calls.append(args)
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timed out')
            return FakeEvaluator(*args)
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(heldout, manifest, EvaluationConfig(), 9, slow_evaluator)
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaisesRegex(ValueError, 'no adaptive reruns'):
                    heldout(manifest, EvaluationConfig(), 10, slow_evaluator)
                self.assertEqual(len(calls), 1)
            finally:
                release.set()
            output = pending.result(timeout=5)
        self.assertTrue(json.loads(output.read_text())['complete'])

    def test_concurrent_claims_have_one_winner_and_complete_json(self):
        path = self.root/'claim.json'
        barrier = threading.Barrier(2)
        def compete(value):
            barrier.wait(timeout=5)
            try:
                write_json_exclusive(path, {'owner': value})
                return True
            except FileExistsError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(compete, value) for value in ('continuation', 'freeze')]
            self.assertEqual(sum(f.result(timeout=5) for f in futures), 1)
        self.assertIn(json.loads(path.read_text())['owner'], ('continuation', 'freeze'))
        self.assertEqual(list(self.root.glob('*.tmp')), [])

    def test_heldout_race_after_both_existence_checks_still_has_one_winner(self):
        manifest = self.freeze(self.source())
        barrier = threading.Barrier(2)
        calls = []
        def publish(path, value):
            if Path(path).name == 'heldout.json':
                barrier.wait(timeout=5)
            write_json_exclusive(path, value)
        def evaluate(*args):
            calls.append(args)
            return FakeEvaluator(*args)
        def compete(seed):
            try:
                heldout(manifest, EvaluationConfig(), seed, evaluate)
                return True
            except ValueError as error:
                self.assertIn('no adaptive reruns', str(error))
                return False
        with patch('accelerator_design.experiments.write_json_exclusive', side_effect=publish):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(compete, seed) for seed in (9, 10)]
                self.assertEqual(sum(f.result(timeout=5) for f in futures), 1)
        self.assertEqual(len(calls), 1)
        self.assertTrue(json.loads((manifest.parent/'heldout.json').read_text())['complete'])
