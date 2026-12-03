import json
import unittest
from unittest.mock import MagicMock, patch

from accelerator_design.core.llm import BudgetExceededError, BudgetTracker, LLMService
from accelerator_design.core.token_estimates import estimate_prompt
from accelerator_design.agents.context import compact, historical_summary, role_payload
from accelerator_design.agents.schemas import role_schema, resolve_response_format
from accelerator_design.agents.methods import AgentMethod


class TokenAccountingTests(unittest.TestCase):
    def test_schema_input_is_reserved_before_request(self):
        factory = MagicMock()
        tracker = BudgetTracker(600, 1, (1, 1))
        service = LLMService(tracker, 'test', client_factory=factory)
        with self.assertRaises(BudgetExceededError) as caught:
            service.complete('designer', [{'role': 'user', 'content': 'x'}], max_completion_tokens=10,
                             response_schema=role_schema('designer', 16))
        factory.assert_not_called()
        self.assertGreater(caught.exception.details['estimation']['schema_tokens_reserved'], 256)

    def test_strict_schema_does_not_replace_local_validation(self):
        from types import SimpleNamespace as NS
        client = MagicMock()
        client.chat.completions.create.return_value = NS(usage=NS(prompt_tokens=20, completion_tokens=10),
            model='gpt-4o-2024-08-06', id='test-response-id',
            choices=[NS(message=NS(content='{"lanes":12,"hypothesis":"invalid choice"}'), finish_reason='stop')])
        tracker = BudgetTracker(10000, 1, (1, 1))
        service = LLMService(tracker, 'gpt-4o', client_factory=lambda: client)
        with self.assertRaisesRegex(ValueError, 'Invalid lane'):
            AgentMethod(service, 16).proposal({})
        sent = client.chat.completions.create.call_args.kwargs['response_format']
        self.assertEqual(sent['type'], 'json_schema')
        self.assertTrue(sent['json_schema']['strict'])
        self.assertNotIn(12, sent['json_schema']['schema']['properties']['lanes']['enum'])
        self.assertEqual(tracker.total_tokens, 30)
        self.assertEqual(tracker.records[0].resolved_model, 'gpt-4o-2024-08-06')
        self.assertEqual(tracker.records[0].response_id, 'test-response-id')

    def test_schema_mode_is_explicit_for_unknown_models(self):
        self.assertEqual(resolve_response_format('auto', 'gpt-4o'), 'json_schema')
        self.assertEqual(resolve_response_format('auto', 'gpt-4o-2024-05-13'), 'json_object')
        self.assertEqual(resolve_response_format('auto', 'unknown-model'), 'json_object')
        self.assertEqual(resolve_response_format('json_schema', 'unknown-model'), 'json_schema')

    def test_token_shortfall_identifies_dollars_remaining(self):
        tracker = BudgetTracker(50000, 10, (2.5, 10))
        tracker.record('prior', 'gpt-4o', 19000, 810)
        with self.assertRaises(BudgetExceededError) as caught:
            tracker.reserve('designer', 'gpt-4o', 32055, 2048)
        detail = caught.exception.details
        self.assertEqual(detail['limiting_budgets'], ['tokens'])
        self.assertEqual(detail['tokens_remaining'], 30190)
        self.assertEqual(detail['next_request_tokens'], 34103)
        self.assertGreater(detail['estimated_dollars_remaining'], 9)
        self.assertEqual(len(tracker.records), 1)

    def test_dollar_shortfall_is_distinct(self):
        tracker = BudgetTracker(1000000, 0.001, (2.5, 10))
        with self.assertRaises(BudgetExceededError) as caught:
            tracker.reserve('designer', 'gpt-4o', 100, 2048)
        self.assertEqual(caught.exception.details['limiting_budgets'], ['dollars'])
        self.assertEqual(caught.exception.code, 'request_reservation')

    def test_both_shortfalls_are_reported(self):
        with self.assertRaises(BudgetExceededError) as caught:
            BudgetTracker(100, .001, (2.5, 10)).reserve('tester', 'gpt-4o', 200, 2048)
        self.assertEqual(caught.exception.details['limiting_budgets'], ['tokens', 'dollars'])

    def test_known_model_count_has_headroom(self):
        messages = [{'role':'user','content':'A repeated measurement. '*1000}]
        estimate = estimate_prompt(messages, 'gpt-4o')
        self.assertEqual(estimate['method'], 'tiktoken_with_headroom')
        self.assertGreater(estimate['prompt_tokens_reserved'], estimate['prompt_tokens_estimate'])
        self.assertLess(estimate['prompt_tokens_reserved'], len(messages[0]['content'])//2)

    def test_unicode_and_special_token_text_are_counted(self):
        estimate = estimate_prompt([{'role':'user','content':'设计验证 <|endoftext|> 🚀'}], 'gpt-4o')
        self.assertGreater(estimate['prompt_tokens_reserved'], 128)

    def test_unknown_model_keeps_fallback(self):
        estimate = estimate_prompt([{'role':'user','content':'x'}], 'unknown-model')
        self.assertEqual(estimate['method'], 'utf8_fallback')
        self.assertEqual(estimate['prompt_tokens_reserved'], 513)

    def test_rejection_never_constructs_client(self):
        factory = MagicMock()
        service = LLMService(BudgetTracker(1, 1, (1, 1)), 'test', client_factory=factory)
        with self.assertRaises(BudgetExceededError):
            service.complete('tester', [{'role':'user','content':'x'}])
        factory.assert_not_called()

    def test_client_setup_error_is_not_charged(self):
        factory = MagicMock(side_effect=ValueError('Missing credential'))
        tracker = BudgetTracker(10000, 1, (1, 1))
        with self.assertRaises(ValueError):
            LLMService(tracker, 'test', client_factory=factory).complete('tester',[{'role':'user','content':'x'}])
        self.assertEqual(tracker.records, [])
        self.assertFalse(tracker.blocked)

    def test_agent_json_mode_is_passed_to_provider(self):
        from types import SimpleNamespace as NS
        client=MagicMock()
        client.chat.completions.create.return_value=NS(usage=NS(prompt_tokens=10,completion_tokens=5),
            choices=[NS(message=NS(content='{"ok":true}'),finish_reason='stop')])
        service=LLMService(BudgetTracker(10000,1,(1,1)),'test',client_factory=lambda:client)
        service.complete('tester',[{'role':'user','content':'Return JSON'}],json_mode=True)
        self.assertEqual(client.chat.completions.create.call_args.kwargs['response_format'], {'type':'json_object'})

    def test_unknown_transport_usage_is_distinguished_from_reported(self):
        tracker = BudgetTracker(10000, 1, (1, 1))
        record = tracker.reserve('tester','test',100,20)
        tracker.reconcile(record)
        summary=tracker.to_dict()
        self.assertEqual(summary['reported_tokens'],0)
        self.assertEqual(summary['retained_reservation_tokens'],120)
        with self.assertRaises(BudgetExceededError) as caught:
            tracker.check_budget()
        self.assertEqual(caught.exception.code,'accounting_blocked')


class ContextTests(unittest.TestCase):
    def test_cycle_guidance_accounts_for_pipeline_cycle_and_does_not_claim_cell_feasibility(self):
        for length in (16, 32, 64):
            for target in (1, 2, 4):
                for role in ('orchestrator', 'designer', 'tester'):
                    with self.subTest(length=length, target=target, role=role):
                        original = {'length':length, 'target_latency':target, 'resource_cap':100}
                        data = role_payload(role, original)
                        options = data['cycle_target_options']
                        lanes = [1, 2, 4, 8, 16, 32, 64]
                        self.assertEqual(options['unpipelined_lanes'],
                            [n for n in lanes if n <= length and length // n <= target])
                        self.assertEqual(options['pipelined_lanes'],
                            [n for n in lanes if n <= length and length // n + 1 <= target])
                        self.assertEqual(data['resource_cap'], 100)
                        self.assertNotIn('cycle_target_options', original)
        self.assertNotIn('cycle_target_options', role_payload('designer', {'length':32}))

    def test_repeated_architectures_do_not_grow_prompt_history(self):
        payload = {'tested_architectures': [{'lanes': 2, 'hypothesis': f'attempt {i}'} for i in range(1000)]}
        self.assertEqual(compact(payload), {'tested_architectures': [{'lanes': 2}]})
        self.assertEqual(len(payload['tested_architectures']), 1000)

    def test_payload_removes_environment_dumps_preserves_diagnostics(self):
        result={'status':'simulate_failed','candidate_hash':'a'*64,'error':'wrong signed sum',
                'tool_versions':{'yosys':'version dump'*2000},'artifacts':'/private/path',
                'evaluation_settings':{'seed':1},'latency':None}
        payload={'best':result,'recent_attempts':[{'number':1,'result':result,
                 'feedback':{'kind':'evaluation_failed','evaluation':result,'tester_diagnosis':{'recommendation':'repair signedness'}}}]}
        reduced=compact(payload)
        self.assertEqual(reduced['best']['error'],'wrong signed sum')
        self.assertNotIn('tool_versions',reduced['best'])
        self.assertEqual(reduced['recent_attempts'][0]['feedback']['tester_diagnosis']['recommendation'],'repair signedness')
        self.assertIn('tool_versions',result)  # Original evidence untouched.

    def test_current_source_and_cases_preserved(self):
        payload={'candidate_source':'module test; endmodule','cases':[{'a':[1]*16,'b':[-1]*16}]}
        self.assertEqual(compact(payload),payload)

    def test_history_does_not_repeat_sources_or_case_vectors(self):
        message={'role':'user','content':'Task\nDATA:\n'+json.dumps({'candidate_source':'x'*20000,'candidate_hash':'abc'})}
        reduced=historical_summary(message)
        self.assertLess(len(reduced['content']),500)
        self.assertIn('abc',reduced['content'])
        answer=historical_summary({'role':'assistant','content':json.dumps({'cases':list(range(1000)),'diagnosis':'done'})})
        self.assertNotIn('cases',json.loads(answer['content']))
        self.assertEqual(json.loads(answer['content'])['case_count'],1000)

    def test_model_roles_receive_architecture_not_repeated_rtl(self):
        payload={'parent_source':'x'*30000,'candidate_source':'y'*30000,
                 'candidate_architecture':{'lanes':8,'storage_mode':'shift'},
                 'cases':[{'a':[1]*16,'b':[-1]*16}]}
        reduced=role_payload('tester',payload)
        self.assertNotIn('candidate_source',reduced)
        self.assertNotIn('parent_source',reduced)
        self.assertEqual(reduced['candidate_architecture']['lanes'],8)
        self.assertEqual(reduced['cases'],payload['cases'])
        self.assertLess(len(json.dumps(reduced)),1000)
