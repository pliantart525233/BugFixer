import argparse
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from bugfixer.profiles import detect, validate_profile, limits
from bugfixer.autonomous import Tools, specialist, apply_edits
from bugfixer.coverage import failure_ids, check_coverage
from bugfixer.runner import run_custom, TestResult
from bugfixer.trace import TraceRecorder
from bugfixer.coordinator import investigate, record_review

class CustomProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name); self.repo=self.root/'repo'; self.repo.mkdir()
        (self.repo/'main.xyz').write_text('a=1\nb=1\n'); (self.repo/'test.xyz').write_text('test a and b\n'); (self.repo/'package.json').write_text('{}')
        self.profile=validate_profile({'image':'local-toolchain:1','test_command':['runner','--all'],'editable_files':['main.xyz'],'success_marker':'ALL PASSED'})
    def test_detection_and_allowlist(self):
        self.assertEqual(detect(self.repo)['suggested_profile'],'custom'); self.assertIn('package.json',detect(self.repo)['build_markers'])
        tools=Tools(self.repo,None,None,'fake','custom',self.profile)
        self.assertIn('package.json',tools.files); self.assertIn('main.xyz',tools.files)
        self.assertEqual(tools.invoke('DiagnosisAgent','read_file',{'path':'main.xyz'})['content'],'a=1\nb=1\n')
        with self.assertRaises(ValueError): apply_edits(self.repo,{'file':'test.xyz','old':'test','new':'skip'},'custom',self.profile)
        with self.assertRaises(ValueError): validate_profile({**self.profile,'image':'--privileged'})
        with self.assertRaises(ValueError): validate_profile({**self.profile,'editable_files':['../secret']})
        with self.assertRaises(ValueError): limits(argparse.Namespace(max_attempts=21))
    def test_generic_runner_contract(self):
        with patch('bugfixer.runner.subprocess.run') as run:
            proc=run.return_value; proc.returncode=0; proc.stdout='ALL PASSED'; proc.stderr=''
            self.assertEqual(run_custom(self.repo,image=self.profile['image'],profile=self.profile).status,'PASSED')
            command=run.call_args.args[0]; self.assertIn('--pull',command); self.assertIn('never',command); self.assertIn('--read-only',command); self.assertEqual(command[-2:],['runner','--all']); self.assertIn('none',command)
            proc.stdout='0 tests'; self.assertEqual(run_custom(self.repo,image=self.profile['image'],profile=self.profile).status,'BLOCKED')
            proc.returncode=1; self.assertEqual(run_custom(self.repo,image=self.profile['image'],profile=self.profile).status,'FAILED')
            proc.returncode=125; self.assertEqual(run_custom(self.repo,image=self.profile['image'],profile=self.profile).status,'BLOCKED')
    def test_coverage_forces_further_investigation(self):
        ids=['test_a','test_b']; trace=TraceRecorder(self.root)
        tools=Tools(self.repo,trace,None,'fake','custom',self.profile,{'diagnosis_actions':5,'failure_coverage':True})
        one={'test_id':'test_a','file':'main.xyz','cause':'a','evidence':'a=1'}
        two={'test_id':'test_b','file':'main.xyz','cause':'b','evidence':'b=1'}
        class Model:
            context=8192
            def __init__(self): self.n=0
            def ask(self,system,payload):
                self.n+=1
                if self.n==1: return {'action':'finish','result':{'cause':'a','failure_coverage':[one]}}
                if self.n==2: return {'action':'read_file','arguments':{'path':'main.xyz'}}
                return {'action':'finish','result':{'cause':'a and b','failure_coverage':[one,two]}}
        m=Model(); result=specialist(m,trace,'DiagnosisAgent',tools,'diagnose',{'observed_failure_ids':ids},'find errors')
        self.assertEqual(m.n,3); self.assertEqual(result['coverage_check']['status'],'MODEL_REPORTED_COMPLETE'); self.assertEqual(result['coverage_check']['unexplained'],[])
        self.assertEqual(check_coverage({'failure_coverage':[one]},ids,set())['unexplained'],ids)
        self.assertEqual(failure_ids('FAILED test_a.py::test_x - error\nFAILED test_a.py::test_y - error','python'),['test_a.py::test_x','test_a.py::test_y'])
    def test_full_generic_workflow_and_application(self):
        class Model:
            def __init__(self,*a,context=8192,**kw): self.context=context; self.n=0
            def ask(self,system,payload):
                if 'You are ManagerAgent' in system: return {'next_agent':payload['allowed_next_agents'][0],'focus':'use evidence'}
                if 'You are ReproductionAgent' in system:
                    if not self.n: self.n+=1; return {'action':'run_test','arguments':{'test_id':None}}
                    return {'action':'finish','result':{'analysis':'a wrong','matches_bug':True,'matched_test_id':None}}
                if 'You are DiagnosisAgent' in system:
                    if not payload['previous_tool_results']: return {'action':'read_file','arguments':{'path':'main.xyz'}}
                    return {'action':'finish','result':{'cause':'a and b incorrect','failure_coverage':[{'test_id':x,'file':'main.xyz','cause':x+' wrong','evidence':x+'=1'} for x in ('a','b')]}}
                return {'action':'finish','result':{'edits':[{'file':'main.xyz','old':'a=1','new':'a=2'},{'file':'main.xyz','old':'b=1','new':'b=2'}]}}
        def fake(workspace,*,image,profile,test_id=None,collect_only=False):
            if collect_only:return TestResult('PASSED',None,'full suite only')
            ok='a=2\nb=2' in (workspace/'main.xyz').read_text()
            return TestResult('PASSED' if ok else 'FAILED',0 if ok else 1,'ALL PASSED' if ok else 'BUGFIXER_FAILED: a\nBUGFIXER_FAILED: b')
        args=argparse.Namespace(repo=str(self.repo),bug='wrong values',language='auto',profile=self.profile,test=None,model='fake',context=8192,image=None,output=str(self.root/'runs'),max_attempts=1)
        with patch('bugfixer.coordinator.LocalModel',Model),patch('bugfixer.coordinator.run_custom',fake): report,out=investigate(args)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED'); self.assertEqual(report['limits']['repair_attempts'],1); self.assertEqual(report['diagnosis_agent']['coverage_check']['status'],'MODEL_REPORTED_COMPLETE')
        self.assertEqual((self.repo/'main.xyz').read_text(),'a=1\nb=1\n'); record_review(out,report,'a'); self.assertEqual((self.repo/'main.xyz').read_text(),'a=2\nb=2\n')
    def test_one_attempt_limit_really_stops(self):
        from test_autonomous import AutonomousTests, ScriptedModel
        class BadModel(ScriptedModel):
            def ask(self,system,payload):
                if 'You are RepairAgent' in system:
                    return {'action':'finish','result':{'edits':[{'file':'test_checkout.py','old':'assert','new':'pass'}]}}
                return super().ask(system,payload)
        case=AutonomousTests(); case.setUp(); self.addCleanup(case.doCleanups)
        case.args.max_attempts=1
        report,out=case.run_case(BadModel)
        self.assertEqual(report['result'],'UNRESOLVED'); self.assertEqual(len(report['attempts']),1)
