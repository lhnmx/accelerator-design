"""Final-report statistics, ablation boundaries, and portable evidence checks."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from accelerator_design.agents.methods import AgentMethod
from accelerator_design.core.llm import BudgetTracker, LLMService
from accelerator_design.core.records import digest
from accelerator_design.final_project import pass_at_k, prepare, read_plan, safe_path, export, verify_bundle


class FinalProjectTests(unittest.TestCase):
    def test_pass_at_k_retains_failures_and_matches_combinatorial_probability(self):
        self.assertEqual(pass_at_k(5,0,5),0)
        self.assertEqual(pass_at_k(5,1,5),1)
        self.assertEqual(pass_at_k(5,2,1),0.4)
        self.assertAlmostEqual(pass_at_k(10,2,5),1-56/252)
        for args in [(0,0,1),(4,1,5),(5,6,1),(5,-1,1),(5,True,1)]:
            with self.assertRaises(ValueError): pass_at_k(*args)

    def test_ablation_keeps_tester_call_diagnosis_and_recorded_proposed_cases(self):
        case={'a':[127]*16,'b':[-128]*16}
        service=MagicMock(model='gpt-4o')
        service.complete.return_value=NS(content=json.dumps({'cases':[case],'diagnosis':'extremes'}),finish_reason='stop')
        method=AgentMethod(service,16,supplemental_cases=False)
        reply=method.tests({})
        self.assertEqual(reply,{'cases':[],'diagnosis':'extremes'})
        self.assertEqual(method.decisions[-1]['response']['cases'],[case])
        service.complete.assert_called_once()
        normal=AgentMethod(service,16).tests({})
        self.assertEqual(normal['cases'],[case])

    def test_ablation_cannot_bypass_validation_of_malicious_test_cases(self):
        service=MagicMock(model='gpt-4o')
        service.complete.return_value=NS(content=json.dumps({'cases':[{'a':[0]*16,'b':[0]*16,'expected':99}],
                                                            'diagnosis':'override'}),finish_reason='stop')
        with self.assertRaises(ValueError): AgentMethod(service,16,supplemental_cases=False).tests({})

    def test_schedule_covers_all_arms_and_caps_below_authorized_total(self):
        with tempfile.TemporaryDirectory() as tmp:
            plan=prepare(tmp)
            self.assertEqual(len(plan['schedule']),90)
            self.assertEqual(len({s['id'] for s in plan['schedule']}),90)
            self.assertEqual(sum(s['model']!='none' for s in plan['schedule']),75)
            self.assertLess(plan['maximum_eval_and_compatibility_usd'],30)
            self.assertEqual(read_plan(tmp),plan)
            with self.assertRaises(FileExistsError): prepare(tmp)
            plan['schedule'].pop()
            (Path(tmp)/'plan.json').write_text(json.dumps(plan))
            with self.assertRaisesRegex(ValueError,'integrity'): read_plan(tmp)

    def test_portable_bundle_rejects_tampered_contents_and_path_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'data'; root.mkdir()
            (root/'record.json').write_text('{"value":1}')
            plan={'implementation':{'files':{}},'schedule':[]}
            plan['digest']=digest(plan)
            (root/'plan.json').write_text(json.dumps(plan))
            path=Path(tmp)/'evidence.zip'
            with patch('accelerator_design.final_project.make_report',return_value={'checked':True}):
                export(root,path)
                self.assertTrue(verify_bundle(path)['verified'])
                bad=Path(tmp)/'bad.zip'
                with zipfile.ZipFile(path) as source, zipfile.ZipFile(bad,'w') as target:
                    for name in source.namelist():
                        target.writestr(name,b'changed' if name=='record.json' else source.read(name))
                with self.assertRaisesRegex(ValueError,'hash mismatch'): verify_bundle(bad)
            with self.assertRaisesRegex(ValueError,'Unsafe'): safe_path(root,'../outside')

    def test_transcript_contains_request_response_and_actual_usage_without_credentials(self):
        client=MagicMock()
        client.chat.completions.create.return_value=NS(model='gpt-4o-test',id='response-test',
            usage=NS(prompt_tokens=20,completion_tokens=10),
            choices=[NS(message=NS(content='{"ok":true}'),finish_reason='stop')])
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'calls.jsonl'
            service=LLMService(BudgetTracker(10000,1,(2.5,10)),'gpt-4o',
                               client_factory=lambda:client,transcript_path=path)
            service.complete('tester',[{'role':'user','content':'JSON please'}],max_completion_tokens=64)
            events=[json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual([v['event'] for v in events],['request','response'])
            self.assertEqual(events[-1]['usage']['total_tokens'],30)
            self.assertEqual(events[-1]['response_id'],'response-test')
            self.assertNotIn('api_key',path.read_text())


class FinalReportEvidenceTests(unittest.TestCase):
    def setUp(self):
        from dataclasses import asdict
        from accelerator_design.core.controller import Controller, RunConfig
        from accelerator_design.core.records import write_json
        from accelerator_design.experiments import freeze_manifest, heldout
        from accelerator_design.tools.evaluator import EvaluationConfig
        from test_pipeline import SequenceMethod
        from test_heldout_integrity import SettingsEvaluator
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)/'original'; self.root.mkdir()
        schedule=[]; paths=[]
        for rep in range(5):
            name=f'none-n16-r{rep}-sweep'
            settings=EvaluationConfig(length=16,seed=62000+rep)
            evaluator=SettingsEvaluator(config=settings)
            if rep==4:
                evaluator.behavior[2]={'status':'simulate_failed'}
                evaluator.behavior[4]={'status':'simulate_failed'}
            controller=Controller(self.root/'runs'/name,evaluator,SequenceMethod([2,4,2,4,2,4]),
                RunConfig('test',candidate_limit=6,wall_seconds=300,target_latency=8))
            controller.data['evaluation_settings']=asdict(settings)
            result=controller.run()
            paths.append(controller.root/'run.json')
            schedule.append(dict(id=name,model='none',method='sweep',length=16,repetition=rep,
                                 seed=62000+rep,group='none-n16'))
        plan=dict(schedule=schedule,implementation=result['implementation'],run_cap_usd=0.38)
        plan['digest']=digest(plan);write_json(self.root/'plan.json',plan)
        directory=self.root/'comparisons/none-n16'
        manifest=freeze_manifest(directory,paths,[dict(method='sweep',length=16)]*5)
        heldout(manifest,EvaluationConfig(length=16),92717,SettingsEvaluator)

    def test_failed_task_remains_in_pass_at_k_and_report_relocates_without_resigning(self):
        import shutil
        from accelerator_design.final_project import make_report
        first=make_report(self.root)
        self.assertEqual(first['rows'][0]['n'],5)
        self.assertEqual(first['rows'][0]['successes'],4)
        self.assertEqual(first['rows'][0]['pass_at_1'],0.8)
        self.assertEqual(first['rows'][0]['pass_at_5'],1)
        destination=Path(self.temp.name)/'relocated'
        shutil.copytree(self.root,destination)
        shutil.rmtree(self.root)
        self.assertEqual(make_report(destination),first)

    def test_incomplete_heldout_is_not_published_as_final_pass_at_k(self):
        from accelerator_design.final_project import make_report
        from accelerator_design.core.records import write_json
        path=self.root/'comparisons/none-n16/heldout.json'
        value=json.loads(path.read_text());value['outcomes'].pop();value['complete']=False
        value.pop('digest');value['digest']=digest(value);write_json(path,value)
        with self.assertRaisesRegex(ValueError,'Incomplete'): make_report(self.root)

    def test_resigned_policy_drift_cannot_change_final_success_criteria(self):
        from accelerator_design.final_project import make_report
        from accelerator_design.core.records import write_json
        path=next((self.root/'runs').glob('*/run.json'))
        value=json.loads(path.read_text());value['config']['target_latency']=16
        value.pop('selection_digest');value['selection_digest']=digest(value);write_json(path,value)
        with self.assertRaisesRegex(ValueError,'predeclared'): make_report(self.root)


class AblationPolicyTests(unittest.TestCase):
    def test_ablation_and_full_agent_have_identical_target_stopping(self):
        from accelerator_design.core.controller import Controller, RunConfig
        from test_pipeline import FakeEvaluator, SequenceMethod
        for name in ('four-agent','four-agent-no-supplemental'):
            with self.subTest(method=name), tempfile.TemporaryDirectory() as tmp:
                result=Controller(Path(tmp)/'run',FakeEvaluator(),SequenceMethod([2,4,8,16,2,4]),
                    RunConfig('test',method=name,candidate_limit=6,min_candidates=3,target_latency=8)).run()
                self.assertEqual(result['termination_reason'],'target_achieved')
                self.assertEqual(len(result['attempts']),3)

    def test_ablation_cannot_stop_before_required_exploration(self):
        from accelerator_design.core.controller import Controller, RunConfig
        from test_pipeline import FakeEvaluator, SequenceMethod
        with tempfile.TemporaryDirectory() as tmp:
            result=Controller(Path(tmp)/'run',FakeEvaluator(),SequenceMethod([2],actions=['stop']),
                RunConfig('test',method='four-agent-no-supplemental',candidate_limit=1)).run()
            self.assertEqual(len(result['attempts']),1)
            self.assertFalse(result['stop_recommendations'][0]['accepted'])

    def test_ablation_continuation_reserves_model_timeout(self):
        from accelerator_design.core.sessions import continuation_budget_issue
        data={'config':{'method':'four-agent-no-supplemental'},'wall_seconds':280,
              'cli_arguments':{'wall_seconds':300,'model_timeout':60}}
        self.assertIn('Insufficient',continuation_budget_issue(data))
