"""Simulated provider responses with real SDK, controller, Icarus and Yosys.

These are integration checks, not model-quality or paid-API experiments.
"""
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

import httpx2
import openai

from accelerator_design.cli import main
from accelerator_design.core.llm import read_usage_journal
from accelerator_design.core.records import write_json
from accelerator_design.core.sessions import load_previous
from accelerator_design.experiments import verify_run


AVAILABLE = all(shutil.which(tool) for tool in ('iverilog', 'vvp', 'yosys'))


@unittest.skipUnless(AVAILABLE, 'Requires iverilog, vvp and yosys')
class AgentSessionIntegrationTests(unittest.TestCase):
    def test_real_tools_and_sdk_preserve_pause_continue_stop_and_cumulative_usage(self):
        for method in ('four-agent', 'single-agent'):
            with self.subTest(method=method), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                active = [root/'test/first']
                proposals, requests, clients = [], [], []
                original = openai.OpenAI

                def transport(request):
                    sent = json.loads(request.content)
                    requests.append(sent)
                    self.assertEqual(sent['response_format']['type'], 'json_schema')
                    role = sent['response_format']['json_schema']['name']
                    payload = json.loads(sent['messages'][-1]['content'].split('\nDATA:\n',1)[1])
                    if role == 'accelerator_orchestrator':
                        answer = {'action':'explore','parent':payload['best_hash'],'reason':'integration fixture'}
                    elif role == 'accelerator_designer':
                        lanes = (2,4,8)[len(proposals)]
                        proposal = {'lanes':lanes,'topology':'ripple','pipelined':False,
                                    'storage_mode':'shift','adder_type':'behavioral'}
                        table = payload['untested_architectures']
                        rows = [dict(zip(table['columns'], row)) for row in table['rows']]
                        choice = next(row['choice'] for row in rows
                                      if all(row[key] == value for key,value in proposal.items()))
                        self.assertIn(choice, sent['response_format']['json_schema']['schema']['properties']['choice']['enum'])
                        answer = {'choice':choice,'hypothesis':'integration fixture'}
                        proposals.append(proposal)
                    elif role == 'accelerator_tester':
                        answer = {'cases':[{'a':[-128]*16,'b':[127]*16}], 'diagnosis':'signed extreme fixture'}
                    elif role == 'accelerator_benchmarker':
                        answer = {'interpretation':'integration fixture; measured evidence stays authoritative'}
                        if len(proposals) in (2,3):
                            write_json(active[0]/'control.json', {'action':'pause' if len(proposals)==2 else 'stop'})
                    else:
                        self.fail('Unexpected provider role: ' + role)
                    body = {'id':f'offline-{len(requests)}','object':'chat.completion','created':1,
                        'model':'gpt-4o-2024-08-06','usage':{'prompt_tokens':10,'completion_tokens':5,'total_tokens':15},
                        'choices':[{'index':0,'message':{'role':'assistant','content':json.dumps(answer)},
                                    'finish_reason':'stop'}]}
                    return httpx2.Response(200,json=body)

                def construct(**kwargs):
                    client = original(base_url='https://offline.invalid/v1',
                        http_client=httpx2.Client(transport=httpx2.MockTransport(transport)), **kwargs)
                    clients.append(client)
                    return client

                try:
                    with patch.dict(os.environ, {'OPENAI_API_KEY':'offline-integration-fixture'}), \
                         patch('openai.OpenAI',side_effect=construct), patch('sys.stdout',new=io.StringIO()):
                        self.assertEqual(main(['run','--team','test','--output',str(root),'--run-id','first',
                            '--method',method,'--candidates','2','--min-candidates','2','--patience','2',
                            '--live','--provider','openai','--model','gpt-4o','--tokens','100000',
                            '--dollars-per-run','1','--input-usd-per-million','1','--output-usd-per-million','1']),0)
                        parent = root/'test/first/run.json'
                        before = parent.read_bytes()
                        first = json.loads(before)
                        verify_run(first)
                        self.assertEqual(first['status'],'paused')
                        self.assertEqual(first['selected']['latency'],4)
                        self.assertEqual(first['usage']['reported_tokens'],120)
                        self.assertEqual(len(clients),1)
                        self.assertTrue(clients[0].is_closed())
                        active[0] = root/'test/second'
                        self.assertEqual(main(['run','--team','test','--output',str(root),'--run-id','second',
                            '--resume',str(parent),'--candidates','1']),0)
                        second_path = root/'test/second/run.json'
                        second = json.loads(second_path.read_text())
                        verify_run(second)
                        self.assertEqual(second['status'],'stopped')
                        self.assertEqual(second['termination_reason'],'user_stop')
                        self.assertEqual(second['parent_run_id'],'first')
                        self.assertEqual(second['selected']['latency'],2)
                        self.assertEqual(second['progress']['distinct_evaluated'],3)
                        self.assertEqual(second['usage']['reported_tokens'],180)
                        self.assertEqual(second['usage']['retained_reservation_tokens'],0)
                        self.assertEqual(second['usage']['records'][:8],first['usage']['records'])
                        self.assertEqual(len(requests),12)
                        self.assertGreater(len(requests[8]['messages']),len(requests[0]['messages']))
                        self.assertTrue(all(len(history)<=8 for history in second['agent_contexts'].values()))
                        roles = {record['role'] for record in second['usage']['records']}
                        self.assertEqual(roles, {'single'} if method=='single-agent' else
                                         {'orchestrator','designer','tester','benchmarker'})
                        self.assertEqual(len(clients),2)
                        self.assertTrue(all(client.is_closed() for client in clients))
                        self.assertEqual(parent.read_bytes(),before)
                        self.assertEqual(read_usage_journal(second_path.parent/'usage.json','second'),second['usage'])
                        self.assertEqual([a['result']['status'] for a in second['attempts']],['pass']*3)
                        self.assertEqual([a['proposal'] for a in second['attempts']],
                                         [dict(p,hypothesis='integration fixture') for p in proposals])
                        self.assertFalse(second['revalidation_pending'])
                        self.assertGreater(second['tool_calls'],first['tool_calls'])
                        with self.assertRaisesRegex(ValueError,'Only paused'):
                            load_previous(second_path)
                finally:
                    for client in clients:
                        client.close()
