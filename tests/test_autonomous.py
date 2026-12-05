import argparse
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from bugfixer.autonomous import apply_edits, Tools, specialist, MAX_ACTIONS
from bugfixer.coordinator import investigate
from bugfixer.runner import TestResult, run_pytest
from bugfixer.trace import TraceRecorder
from bugfixer.workspace import WorkspaceError


class ScriptedModel:
    """Deterministic simulation of a model selecting real actions, not real inference."""
    def __init__(self, model, context, trace=None, thinking=True):
        self.context = context
        self.calls = {}

    def ask(self, system, payload):
        role = next(x for x in ('ManagerAgent','ReproductionAgent','DiagnosisAgent','RepairAgent') if f'You are {x}' in system)
        if role == 'ManagerAgent':
            return {'next_agent':payload['allowed_next_agents'][0], 'focus':'Use actual evidence', 'reason':'Continue'}
        n=self.calls.get(role,0); self.calls[role]=n+1
        if role=='ReproductionAgent':
            if n==0 and not payload['task_data'].get('initial_test_evidence'):
                return {'action':'run_test','arguments':{'test_id':'test_checkout.py::test_threshold_order'}}
            return {'action':'finish','result':{'analysis':'Wrong checkout total','matches_bug':True,'suspected_files':['checkout.py','pricing.py']}}
        if role=='DiagnosisAgent':
            if n==0: return {'action':'read_file','arguments':{'path':'pricing.py'}}
            if n==1: return {'action':'search_code','arguments':{'query':'discount_rate'}}
            return {'action':'finish','result':{'cause':'Wrong comparison and sign','file':'pricing.py','evidence':'threshold test','confidence':'high'}}
        if n==0: return {'action':'read_file','arguments':{'path':'checkout.py'}}
        return {'action':'finish','result':{'edits':[
            {'file':'pricing.py','old':'subtotal > 100','new':'subtotal >= 100'},
            {'file':'checkout.py','old':'subtotal + subtotal *','new':'subtotal - subtotal *'}], 'reason':'Correct threshold and sign'}}


class AutonomousTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name); self.repo=self.base/'repo'
        shutil.copytree(Path(__file__).resolve().parents[1]/'examples'/'broken_checkout', self.repo)
        self.args=argparse.Namespace(repo=str(self.repo),bug='Discount and checkout are wrong at threshold',test=None,
                                    model='fake',context=8192,image='fake',output=str(self.base/'runs'))
        self.calls=[]

    def fake_tests(self, workspace, *, image, test_id=None, collect_only=False):
        self.calls.append((test_id,collect_only))
        if collect_only:
            return TestResult('PASSED',0,'test_checkout.py::test_threshold_order\ntest_checkout.py::test_below_threshold\n2 tests collected')
        ok='subtotal >= 100' in (workspace/'pricing.py').read_text() and 'subtotal - subtotal *' in (workspace/'checkout.py').read_text()
        return TestResult('PASSED' if ok else 'FAILED',0 if ok else 1,'passed' if ok else 'test_threshold_order failed')

    def run_case(self, cls=ScriptedModel):
        with patch('bugfixer.coordinator.LocalModel',cls),patch('bugfixer.coordinator.run_pytest',self.fake_tests):
            return investigate(self.args)

    def test_automatic_discovery_multifile_repair_and_trace(self):
        before={p.name:p.read_bytes() for p in self.repo.glob('*.py')}
        report,out=self.run_case()
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED')
        self.assertEqual(report['test_id'],'test_checkout.py::test_threshold_order')
        self.assertEqual(len(report['manager_decisions']),3)
        self.assertEqual(set(report['attempts'][0]['changed_files']),{'pricing.py','checkout.py'})
        self.assertEqual(self.calls,[(None,True),('test_checkout.py::test_threshold_order',False),(None,False),('test_checkout.py::test_threshold_order',False),(None,False)])
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.repo.glob('*.py')})
        trace=[json.loads(line) for line in (out/'trace.jsonl').read_text().splitlines()]
        self.assertTrue(any(e['agent']=='DiagnosisAgent' and e['kind']=='tool.result' for e in trace))
        self.assertIn('ManagerAgent',(out/'agent_inspector.html').read_text())
        self.assertIn('+++ b/pricing.py',(out/'proposed_fix.patch').read_text())

    def test_duplicate_partial_patch_is_not_retested_and_feedback_survives(self):
        class PartialThenFixed(ScriptedModel):
            def ask(self,system,payload):
                if 'You are RepairAgent' in system:
                    n=self.calls.get('repair',0); self.calls['repair']=n+1
                    if n < 2:
                        return {'action':'finish','result':{'edits':[{'file':'pricing.py','old':'subtotal > 100','new':'subtotal >= 100'}],'reason':'Fix comparison'}}
                    return {'action':'finish','result':{'edits':[{'file':'pricing.py','old':'subtotal > 100','new':'subtotal >= 100'},{'file':'checkout.py','old':'subtotal + subtotal *','new':'subtotal - subtotal *'}],'reason':'Fix both'}}
                return super().ask(system,payload)
        report,out=self.run_case(PartialThenFixed)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED')
        self.assertEqual(len(report['attempts']),2)
        self.assertIn('Duplicate failed patch',report['attempts'][1]['proposal_corrections'][0]['error'])
        self.assertIn('selected_test',report['attempts'][1])
        self.assertIn('baseline_full_suite',report)
        self.assertEqual(set(report['attempts'][1]['changed_files']),{'pricing.py','checkout.py'})

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "Install host pytest to run real-pytest regression test")
    def test_partial_repair_retained_and_rediagnosed_against_real_pytest(self):
        import subprocess
        self.args.failure_coverage=False  # isolate retry regression from new pre-repair coverage gate
        import sys
        from bugfixer.application import apply_verified
        test_case = self
        class AnchoredManager(ScriptedModel):
            def ask(self,system,payload):
                if 'You are ManagerAgent' in system:
                    return {'next_agent':payload['allowed_next_agents'][0], 'focus':'Change pricing threshold only', 'reason':'Anchored on initial cause'}
                if 'You are ReproductionAgent' in system:
                    if not self.calls.get('reproduced'):
                        self.calls['reproduced']=True
                        return {'action':'run_test','arguments':{'test_id':'test_checkout.py::test_exact_threshold'}}
                    return {'action':'finish','result':{'analysis':'wrong threshold','matches_bug':True}}
                if 'You are DiagnosisAgent' in system:
                    if 'remaining_failures' in payload['task_data']:
                        if not self.calls.get('rediagnosed'):
                            self.calls['rediagnosed']=True
                            test_case.assertIn('2 failed',payload['task_data']['remaining_failures'])
                            return {'action':'read_file','arguments':{'path':'pricing.py'}}
                        test_case.assertIn('subtotal >= 100',payload['previous_tool_results'][-1]['result']['content'])
                        return {'action':'finish','result':{'cause':'Discount added rather than subtracted','file':'checkout.py'}}
                    return {'action':'finish','result':{'cause':'Wrong threshold','file':'pricing.py'}}
                if not self.calls.get('partial'):
                    self.calls['partial']=True
                    return {'action':'finish','result':{'edits':[{'file':'pricing.py','old':'subtotal > 100','new':'subtotal >= 100'}]}}
                test_case.assertIn('retained partial repair',payload['task_data']['workspace_state'])
                test_case.assertIn('2 failed',payload['task_data']['remaining_test_evidence'])
                test_case.assertNotIn('Change pricing threshold only',payload['manager_focus'])
                test_case.assertEqual(payload['task_data']['diagnosis']['file'],'checkout.py')
                return {'action':'finish','result':{'edits':[{'file':'checkout.py','old':'subtotal + subtotal *','new':'subtotal - subtotal *'}]}}
        def actual_pytest(workspace, *, image, test_id=None, collect_only=False):
            cmd=[sys.executable,'-B','-m','pytest','-q','-p','no:cacheprovider']
            if collect_only: cmd.append('--collect-only')
            if test_id: cmd.append(test_id)
            result=subprocess.run(cmd,cwd=workspace,capture_output=True,text=True,timeout=30)
            return TestResult('PASSED' if result.returncode==0 else 'FAILED',result.returncode,result.stdout+result.stderr)
        with patch('bugfixer.coordinator.LocalModel',AnchoredManager),patch('bugfixer.coordinator.run_pytest',actual_pytest):
            report,out=investigate(self.args)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED')
        self.assertEqual(len(report['attempts']),2)
        self.assertIn('2 failed',report['attempts'][0]['full_test_suite']['output'])
        self.assertIn('5 passed',report['attempts'][1]['full_test_suite']['output'])
        self.assertEqual(set(report['attempts'][1]['changed_files']),{'pricing.py','checkout.py'})
        self.assertIn('+++ b/pricing.py',(out/'proposed_fix.patch').read_text())
        self.assertIn('+++ b/checkout.py',(out/'proposed_fix.patch').read_text())
        self.assertIn('subtotal > 100',(self.repo/'pricing.py').read_text())
        self.assertIn('subtotal + subtotal *',(self.repo/'checkout.py').read_text())
        applied=apply_verified(out,report)
        self.assertEqual(set(applied['files']),{'pricing.py','checkout.py'})
        self.assertIn('subtotal >= 100',(self.repo/'pricing.py').read_text())
        self.assertIn('subtotal - subtotal *',(self.repo/'checkout.py').read_text())

    def test_explicit_test_still_works(self):
        self.args.test='test_checkout.py::test_threshold_order'
        report,_=self.run_case()
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED')
        self.assertFalse(any(c[1] for c in self.calls))

    def test_full_suite_runs_once_after_repair(self):
        class FullModel(ScriptedModel):
            def ask(self,system,payload):
                if 'You are ReproductionAgent' in system and not self.calls.get('full'):
                    self.calls['full']=1; return {'action':'run_test','arguments':{'test_id':None}}
                if 'You are ReproductionAgent' in system:
                    return {'action':'finish','result':{'analysis':'failure matches','matches_bug':True}}
                return super().ask(system,payload)
        report,_=self.run_case(FullModel)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED')
        self.assertEqual(self.calls,[(None,True),(None,False),(None,False)])
        self.assertNotIn('selected_test',report['attempts'][0])

    def test_manager_cannot_bypass_required_stage(self):
        class WrongManager(ScriptedModel):
            def ask(self,system,payload):
                if 'You are ManagerAgent' in system: return {'next_agent':'approve_without_tests'}
                return super().ask(system,payload)
        report,out=self.run_case(WrongManager)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED')
        self.assertIn('policy.rejected',(out/'trace.jsonl').read_text())

    def test_manager_premature_stop_after_reproduction_is_overridden(self):
        class PrematureStop(ScriptedModel):
            def ask(self,system,payload):
                if 'You are ManagerAgent' in system and payload['allowed_next_agents'][0]=='DiagnosisAgent':
                    return {'next_agent':'stop','focus':'Skip diagnosis','reason':'Already diagnosed'}
                return super().ask(system,payload)
        report,out=self.run_case(PrematureStop)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED')
        decision=report['manager_decisions'][1]
        self.assertEqual(decision['requested_next_agent'],'stop')
        self.assertEqual(decision['next_agent'],'DiagnosisAgent')
        self.assertTrue(decision['policy_override'])
        self.assertNotIn('Skip',decision['focus'])
        self.assertTrue(report['attempts'])

    def test_flat_tool_arguments_recovered_with_scope_validation(self):
        class FlatModel:
            context=8192
            def __init__(self): self.calls=0
            def ask(self,*args):
                self.calls+=1
                if self.calls==1: return {'action':'read_file','path':'../secret.py'}
                if self.calls==2: return {'action':'read_file','path':'pricing.py','start_line':1,'end_line':50}
                return {'action':'finish','result':{'cause':'wrong threshold'}}
        trace=TraceRecorder(self.base)
        result=specialist(FlatModel(),trace,'DiagnosisAgent',Tools(self.repo,trace,None,'fake'),'test',{},'')
        self.assertEqual(result['cause'],'wrong threshold')
        calls=[e for e in trace.events if e['kind']=='tool.result']
        self.assertEqual([e['status'] for e in calls],['ERROR','DONE'])
        self.assertEqual(calls[1]['details']['result']['file'],'pricing.py')

    def test_failed_patch_never_exceeds_three_attempts(self):
        class InvalidPatch(ScriptedModel):
            def ask(self,system,payload):
                if 'You are RepairAgent' in system: return {'action':'finish','result':{'edits':[{'file':'test_checkout.py','old':'assert','new':'pass'}]}}
                return super().ask(system,payload)
        report,_=self.run_case(InvalidPatch)
        self.assertEqual(report['result'],'UNRESOLVED')
        self.assertEqual(len(report['attempts']),3)
        self.assertNotIn('proposed_patch',report)

    def test_unrelated_failure_not_repaired(self):
        class Unrelated(ScriptedModel):
            def ask(self,system,payload):
                if 'You are ReproductionAgent' in system and self.calls.get('ReproductionAgent'):
                    return {'action':'finish','result':{'analysis':'Unrelated','matches_bug':False}}
                return super().ask(system,payload)
        report,_=self.run_case(Unrelated)
        self.assertEqual(report['result'],'UNCONFIRMED')
        self.assertEqual(report['attempts'],[])

    def test_patch_validation_is_transactional_for_invalid_edits(self):
        old=(self.repo/'pricing.py').read_bytes()
        with self.assertRaises(WorkspaceError):
            apply_edits(self.repo,{'edits':[{'file':'pricing.py','old':'subtotal > 100','new':'subtotal >= 100'},
                                          {'file':'test_checkout.py','old':'assert','new':'pass'}]})
        self.assertEqual((self.repo/'pricing.py').read_bytes(),old)
        (self.repo/'conftest.py').write_text('x=1\n')
        with self.assertRaises(WorkspaceError):
            apply_edits(self.repo,{'edits':[{'file':'conftest.py','old':'x=1','new':'x=2'}]})

    def test_tools_reject_unapproved_actions(self):
        tools=Tools(self.repo,None,None,'fake')
        for role,action,args in [('DiagnosisAgent','read_file',{'path':'../secret.py'}),('DiagnosisAgent','run_test',{'test_id':None}),('ReproductionAgent','run_test',{'test_id':'not-discovered.py::test_a'}),('RepairAgent','shell',{})]:
            with self.assertRaises(ValueError): tools.invoke(role,action,args)

    def test_action_budget_enforced(self):
        class Looper:
            context=8192
            def __init__(self): self.calls=0
            def ask(self,*args): self.calls+=1; return {'action':'list_files','arguments':{}}
        model=Looper(); trace=TraceRecorder(self.base)
        result=specialist(model,trace,'DiagnosisAgent',Tools(self.repo,trace,None,'fake'),'test',{},'')
        self.assertIn('error',result)
        self.assertEqual(model.calls,MAX_ACTIONS+1)
        self.assertEqual(sum(e['kind']=='tool.request' for e in trace.events),MAX_ACTIONS)

    def test_docker_command_is_readonly_and_collect_only(self):
        with patch('bugfixer.runner.subprocess.run') as run:
            run.return_value.returncode=0; run.return_value.stdout=''; run.return_value.stderr=''
            run_pytest(self.repo,image='fake',collect_only=True)
            command=run.call_args.args[0]
            self.assertIn('--collect-only',command)
            self.assertIn('--network',command)
            self.assertTrue(any(x.endswith('target=/workspace,readonly') for x in command))

if __name__=='__main__': unittest.main()
