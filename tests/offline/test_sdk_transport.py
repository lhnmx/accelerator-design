"""Real SDK serialization/retry behavior through a local in-memory transport."""
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx2
import openai

from accelerator_design import cli
from accelerator_design.agents.methods import AgentMethod
from accelerator_design.agents.schemas import role_schema
from accelerator_design.core.llm import BudgetExceededError, BudgetTracker, LLMService, read_usage_journal
from test_pipeline import FakeEvaluator


def completion(content='{"ok":true}', *, finish='stop', choices=True):
    return {'id':'offline-response', 'object':'chat.completion', 'created':1,
            'model':'gpt-4o-2024-08-06',
            'usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},
            'choices':[{'index':0,'message':{'role':'assistant','content':content},
                        'finish_reason':finish}] if choices else []}


@contextmanager
def sdk_transport(handler):
    original = openai.OpenAI
    calls, clients = [], []
    def transport(request):
        calls.append(request)
        return handler(request)
    def construct(**kwargs):
        client = original(base_url='https://offline.invalid/v1',
            http_client=httpx2.Client(transport=httpx2.MockTransport(transport)), **kwargs)
        clients.append(client)
        return client
    try:
        with patch.dict(os.environ, {'OPENAI_API_KEY':'offline-fixture'}), \
             patch('openai.OpenAI', side_effect=construct) as factory:
            yield calls, clients, factory
    finally:
        for client in clients:
            client.close()


class SDKTransportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tracker = BudgetTracker(100000, 1, (1, 1))
        self.tracker.bind_journal(self.root/'usage.json')
        self.service = LLMService(self.tracker, 'gpt-4o', timeout=1)

    def ask(self, **kwargs):
        return self.service.complete('tester', [{'role':'user','content':'Return JSON'}], **kwargs)

    def journal(self):
        return read_usage_journal(self.root/'usage.json', self.root.name)

    def test_real_sdk_serializes_strict_schema_and_preserves_response_accounting(self):
        with sdk_transport(lambda req: httpx2.Response(200, json=completion())) as (calls, clients, factory):
            response = self.ask(response_schema=role_schema('tester', 16))
            sent = json.loads(calls[0].content)
            self.assertEqual(calls[0].url.path, '/v1/chat/completions')
            self.assertEqual(sent['response_format']['type'], 'json_schema')
            self.assertTrue(sent['response_format']['json_schema']['strict'])
            self.assertEqual(sent['max_completion_tokens'], 2048)
            self.assertEqual(factory.call_args.kwargs['max_retries'], 0)
            self.assertEqual(response.usage.total_tokens, 15)
            record = self.journal()['records'][0]
            self.assertEqual(record['response_id'], 'offline-response')
            self.assertEqual(record['resolved_model'], 'gpt-4o-2024-08-06')
            self.assertEqual(record['state'], 'reported')

    def test_sdk_transports_indexed_design_and_maps_only_the_current_table(self):
        choices = [dict(lanes=n, topology='ripple', pipelined=False,
                        storage_mode='mux', adder_type='behavioral') for n in (2, 4)]
        body = completion('{"choice":1,"hypothesis":"more lanes"}')
        with sdk_transport(lambda req: httpx2.Response(200, json=body)) as (calls, _, _):
            proposal = AgentMethod(self.service, 16).proposal({'untested_architectures':choices})
            sent = json.loads(calls[0].content)
            self.assertEqual(sent['response_format']['json_schema']['schema']['properties']['choice']['enum'], [0, 1])
            payload = json.loads(sent['messages'][-1]['content'].split('\nDATA:\n', 1)[1])
            self.assertEqual(payload['untested_architectures']['rows'][1],
                             [1, 4, 'ripple', False, 'mux', 'behavioral'])
            self.assertEqual(proposal, dict(choices[1], hypothesis='more lanes'))
            self.assertEqual(self.journal()['reported_tokens'], 15)

    def test_action_schema_tracks_current_legal_parents_in_both_agent_modes(self):
        incumbent, failed, next_best = 'a'*64, 'b'*64, 'c'*64
        for single in (False, True):
            with self.subTest(single=single):
                method = AgentMethod(self.service, 16, single=single)
                body = completion(json.dumps({'action':'stop', 'parent':None, 'reason':'offline'}))
                states = [
                    {'explore_parent':incumbent, 'repair_parents':[]},
                    {'explore_parent':incumbent, 'repair_parents':[failed, failed]},
                    {'explore_parent':next_best, 'repair_parents':[failed]},
                ]
                with sdk_transport(lambda req: httpx2.Response(200, json=body)) as (calls, _, _):
                    for options in states:
                        method.action({'action_options':options})
                    schemas = [json.loads(call.content)['response_format']['json_schema']['schema']
                               for call in calls]
                    for schema in schemas:
                        self.assertFalse(schema['additionalProperties'])
                        self.assertEqual(schema['required'], ['action', 'parent', 'reason'])
                    props = [schema['properties'] for schema in schemas]
                    self.assertEqual(props[0]['action']['enum'], ['explore', 'stop'])
                    self.assertEqual(props[0]['parent']['enum'], [incumbent, None])
                    self.assertEqual(props[1]['action']['enum'], ['explore', 'repair', 'stop'])
                    self.assertEqual(props[1]['parent']['enum'], [incumbent, failed, None])
                    self.assertEqual(props[2]['parent']['enum'], [next_best, failed, None])
                # The fixture closes SDK clients; use a new service for the next mode.
                self.service = LLMService(self.tracker, 'gpt-4o', timeout=1)

    def test_retryable_http_failures_are_not_retried_and_unknown_usage_stays_reserved(self):
        for status in (429, 500, 503):
            with self.subTest(status=status):
                tracker = BudgetTracker(100000, 1, (1,1))
                tracker.bind_journal(self.root/str(status)/'usage.json')
                service = LLMService(tracker, 'gpt-4o')
                with sdk_transport(lambda req: httpx2.Response(status, headers={'retry-after':'0'},
                        json={'error':{'message':'injected failure','type':'offline'}})) as (calls, _, _):
                    with self.assertRaises(openai.APIStatusError):
                        service.complete('tester',[{'role':'user','content':'x'}])
                    self.assertEqual(len(calls), 1)
                    self.assertTrue(tracker.blocked)
                    with self.assertRaises(BudgetExceededError):
                        service.complete('tester',[{'role':'user','content':'x'}])
                    self.assertEqual(len(calls), 1)
                    usage = read_usage_journal(self.root/str(status)/'usage.json',str(status))
                    self.assertGreater(usage['retained_reservation_tokens'], 0)
                    self.assertEqual(usage['reported_tokens'], 0)

    def test_timeout_and_connection_failures_do_not_retry(self):
        for failure in (httpx2.ReadTimeout, httpx2.ConnectError):
            with self.subTest(failure=failure.__name__):
                tracker = BudgetTracker(100000, 1, (1,1))
                service = LLMService(tracker, 'gpt-4o')
                def fail(request):
                    raise failure('injected transport failure', request=request)
                with sdk_transport(fail) as (calls, _, _):
                    with self.assertRaises(openai.APIConnectionError):
                        service.complete('tester',[{'role':'user','content':'x'}])
                    self.assertEqual(len(calls), 1)
                    self.assertTrue(tracker.blocked)
                    self.assertGreater(tracker.to_dict()['retained_reservation_tokens'], 0)

    def test_empty_choices_keep_reported_usage(self):
        with sdk_transport(lambda req: httpx2.Response(200, json=completion(choices=False))):
            with self.assertRaisesRegex(ValueError, 'no choices'):
                self.ask()
        self.assertEqual(self.journal()['reported_tokens'], 15)
        self.assertEqual(self.journal()['retained_reservation_tokens'], 0)

    def test_truncated_role_reply_keeps_reported_usage(self):
        body = completion('{"interpretation":"truncated"}', finish='length')
        with sdk_transport(lambda req: httpx2.Response(200, json=body)):
            with self.assertRaisesRegex(ValueError, 'Incomplete model response'):
                AgentMethod(self.service, 16).interpret({'metrics':{}})
        self.assertEqual(self.journal()['reported_tokens'], 15)
        self.assertEqual(self.service.tracker.records[0].state, 'reported')

    def test_one_client_per_service_retains_per_request_timeout_and_closes_explicitly(self):
        with sdk_transport(lambda req: httpx2.Response(200, json=completion())) as (calls, clients, factory):
            self.ask()
            self.service.timeout = .25
            self.ask()
            self.assertEqual(factory.call_count, 1)
            self.assertEqual(calls[1].extensions['timeout']['read'], .25)
            self.service.close()
            self.assertTrue(clients[0].is_closed())
            with self.assertRaisesRegex(RuntimeError, 'closed'):
                self.ask()
            self.assertEqual(len(calls), 2)
            self.assertEqual(self.journal()['reported_tokens'], 30)

    def test_cli_closes_its_client_after_success_or_provider_failure(self):
        for failure in (False, True):
            with self.subTest(failure=failure):
                def handler(request):
                    sent = json.loads(request.content)
                    role = sent['response_format']['json_schema']['name']
                    payload = json.loads(sent['messages'][-1]['content'].split('\nDATA:\n',1)[1])
                    if failure and role == 'accelerator_designer':
                        return httpx2.Response(429,json={'error':{'message':'injected','type':'offline'}})
                    answers = {
                        'accelerator_orchestrator': {'action':'explore','parent':payload.get('best_hash'),'reason':'offline'},
                        'accelerator_designer': {'choice':0,'hypothesis':'offline'},
                        'accelerator_tester': {'cases':[],'diagnosis':'offline'},
                        'accelerator_benchmarker': {'interpretation':'offline'}}
                    return httpx2.Response(200,json=completion(json.dumps(answers[role])))
                with sdk_transport(handler) as (calls, clients, factory), \
                     patch('accelerator_design.cli.Evaluator', FakeEvaluator), patch('sys.stdout',new=io.StringIO()):
                    code = cli.main(['run','--team','test','--output',str(self.root),'--run-id',str(failure).lower(),
                        '--method','four-agent','--candidates','1','--live','--provider','openai','--model','gpt-4o',
                        '--dollars-per-run','1','--input-usd-per-million','1','--output-usd-per-million','1'])
                    self.assertEqual(code, 1 if failure else 0)
                    self.assertEqual(len(calls), 2 if failure else 4)
                    self.assertEqual(factory.call_count, 1)
                    self.assertTrue(all(client.is_closed() for client in clients))
