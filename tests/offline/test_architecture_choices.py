"""Strict choices use current controller-owned rows, never model-owned parameters."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock

from accelerator_design.agents.methods import AgentMethod
from accelerator_design.core.controller import Controller, RunConfig
from accelerator_design.core.llm import BudgetTracker, LLMService
from accelerator_design.core.records import digest
from accelerator_design.core.sessions import load_previous
from accelerator_design.baselines.templates import render
from accelerator_design.experiments import verify_run
from test_pipeline import FakeEvaluator


def architecture(lanes):
    return dict(lanes=lanes, topology='ripple', pipelined=False,
                storage_mode='mux', adder_type='behavioral')


class ArchitectureChoiceTests(unittest.TestCase):
    def service(self, response):
        service = MagicMock(model='gpt-4o')
        service.complete.return_value = NS(content=json.dumps(response), finish_reason='stop')
        return service

    def test_choice_maps_to_current_row_and_cannot_override_parameters(self):
        service = self.service({'choice':0, 'hypothesis':'current row'})
        method = AgentMethod(service, 16)
        original = {'untested_architectures':[architecture(2), architecture(4)]}
        first = method.proposal(original)
        second = method.proposal({'untested_architectures':[architecture(4)]})
        self.assertEqual(first, dict(architecture(2), hypothesis='current row'))
        self.assertEqual(second, dict(architecture(4), hypothesis='current row'))
        self.assertEqual(original['untested_architectures'], [architecture(2), architecture(4)])
        for call, count in zip(service.complete.call_args_list, (2, 1)):
            schema = call.kwargs['response_schema']['schema']
            self.assertEqual(schema['properties']['choice']['enum'], list(range(count)))
            self.assertNotIn('lanes', schema['properties'])
            payload = json.loads(call.args[1][-1]['content'].split('\nDATA:\n', 1)[1])
            table = payload['untested_architectures']
            self.assertEqual(table['columns'][0], 'choice')
            self.assertEqual([row[0] for row in table['rows']], list(range(count)))
            self.assertNotIn('architecture_choice_count', payload)

    def test_malformed_or_stale_choices_are_rejected_locally(self):
        replies = [{'choice':v, 'hypothesis':'bad'} for v in (-1, 2, True, 0.0, '0', None)]
        replies += [{'choice':0}, {'choice':0, 'hypothesis':None},
                    {'choice':0, 'hypothesis':'override', 'lanes':16}]
        for reply in replies:
            with self.subTest(reply=reply):
                with self.assertRaises(ValueError):
                    AgentMethod(self.service(reply), 16).proposal(
                        {'untested_architectures':[architecture(2), architecture(4)]})

    def test_empty_choice_table_makes_no_paid_request(self):
        service = self.service({'choice':0, 'hypothesis':'unused'})
        with self.assertRaisesRegex(ValueError, 'No untested'):
            AgentMethod(service, 16).proposal({'untested_architectures':[]})
        service.complete.assert_not_called()

    def test_invalid_returned_choice_keeps_reported_usage(self):
        client = MagicMock()
        client.chat.completions.create.return_value = NS(
            usage=NS(prompt_tokens=20, completion_tokens=10), id='offline-choice',
            model='gpt-4o-2024-08-06', choices=[NS(finish_reason='stop',
                message=NS(content='{"choice":2,"hypothesis":"outside table"}'))])
        tracker = BudgetTracker(100000, 1, (1, 1))
        service = LLMService(tracker, 'gpt-4o', client_factory=lambda:client)
        with self.assertRaisesRegex(ValueError, 'Invalid architecture choice'):
            AgentMethod(service, 16).proposal({'untested_architectures':[architecture(2)]})
        self.assertEqual(tracker.total_tokens, 30)
        self.assertEqual(len(tracker.records), 1)
        self.assertEqual(tracker.records[0].state, 'reported')

    def test_current_row_selection_remains_distinct_across_continuation_in_both_modes(self):
        for single in (False, True):
            with self.subTest(single=single), tempfile.TemporaryDirectory() as tmp:
                service = MagicMock(model='gpt-4o')
                def complete(role, messages, **kwargs):
                    output = kwargs['response_schema']['name']
                    payload = json.loads(messages[-1]['content'].split('\nDATA:\n', 1)[1])
                    replies = {
                        'accelerator_orchestrator': {'action':'explore',
                            'parent':payload.get('best_hash'), 'reason':'offline'},
                        'accelerator_designer': {'choice':0, 'hypothesis':'first current row'},
                        'accelerator_tester': {'cases':[], 'diagnosis':'fixed suite'},
                        'accelerator_benchmarker': {'interpretation':'measured'},
                        'accelerator_diagnosis': {'diagnosis':'constraint', 'recommendation':'next row'},
                    }
                    return NS(content=json.dumps(replies[output]), finish_reason='stop')
                service.complete.side_effect = complete
                name = 'single-agent' if single else 'four-agent'
                config = dict(method=name, min_candidates=2, patience=4)
                first = Controller(Path(tmp)/'first', FakeEvaluator(), AgentMethod(service, 16, single=single),
                                   RunConfig('test', candidate_limit=2, **config))
                first.data['cli_arguments'] = {'command':'run'}
                first.run()
                source = Path(tmp)/'first/run.json'; before = source.read_bytes()
                second = Controller(Path(tmp)/'second', FakeEvaluator(), AgentMethod(service, 16, single=single),
                                    RunConfig('test', candidate_limit=4, **config), previous=load_previous(source)).run()
                attempts = second['attempts']
                self.assertEqual(len(attempts), 4)
                self.assertEqual(len({a['candidate_hash'] for a in attempts}), 4)
                self.assertTrue(all(a.get('result') for a in attempts))
                self.assertNotIn(digest(render(1)), {a['candidate_hash'] for a in attempts})
                self.assertEqual(source.read_bytes(), before)
                verify_run(second)
