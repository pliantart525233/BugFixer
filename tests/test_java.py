import argparse
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch
from bugfixer.autonomous import Tools, apply_edits, source_index
from bugfixer.coordinator import investigate
from bugfixer.runner import TestResult, run_junit
from bugfixer.workspace import WorkspaceError

MAIN='src/main/java/demo/Shipping.java'
TEST='src/test/java/demo/ShippingTest.java'

class JavaModel:
    def __init__(self,*args,context=8192,**kwargs): self.context=context; self.calls={}
    def ask(self,system,payload):
        role=next(r for r in ('ManagerAgent','ReproductionAgent','DiagnosisAgent','RepairAgent') if f'You are {r}' in system)
        if role=='ManagerAgent': return {'next_agent':payload['allowed_next_agents'][0],'focus':'Use evidence','reason':'Continue'}
        n=self.calls.get(role,0); self.calls[role]=n+1
        if role=='ReproductionAgent':
            if n==0: return {'action':'run_test','arguments':{'test_id':None}}
            return {'action':'finish','result':{'analysis':'Threshold fails','matches_bug':True,'matched_test_id':None}}
        if role=='DiagnosisAgent':
            if n==0: return {'action':'read_file','arguments':{'path':MAIN}}
            return {'action':'finish','result':{'cause':'Exclusive threshold','file':MAIN,'evidence':'50 fails','confidence':'high'}}
        return {'action':'finish','result':{'edits':[{'file':MAIN,'old':'subtotal > 50','new':'subtotal >= 50'}],'reason':'Include threshold'}}

class JavaTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup); self.root=Path(self.temp.name)
        self.repo=self.root/'repo'; shutil.copytree(Path(__file__).resolve().parents[1]/'examples'/'broken_java',self.repo)
    def test_index_read_and_patch_java(self):
        self.assertEqual(set(source_index(self.repo,'java')),{MAIN,TEST})
        tools=Tools(self.repo,None,None,'fake','java')
        self.assertIn('class Shipping',tools.invoke('DiagnosisAgent','read_file',{'path':MAIN})['content'])
        patch_text,changed=apply_edits(self.repo,{'edits':[{'file':MAIN,'old':'subtotal > 50','new':'subtotal >= 50'}]},'java')
        self.assertEqual(changed,[MAIN]); self.assertIn('+++ b/'+MAIN,patch_text)
    def test_java_test_and_build_files_protected(self):
        original=(self.repo/MAIN).read_bytes()
        for name in (TEST,'pom.xml','../Shipping.java'):
            with self.assertRaises(WorkspaceError): apply_edits(self.repo,{'edits':[{'file':MAIN,'old':'subtotal > 50','new':'subtotal >= 50'},{'file':name,'old':'x','new':'y'}]},'java')
            self.assertEqual((self.repo/MAIN).read_bytes(),original)
    def test_junit_container_and_exit_codes(self):
        with patch('bugfixer.runner.subprocess.run') as run:
            proc=run.return_value; proc.returncode=0; proc.stdout='[         4 tests successful      ]'; proc.stderr=''
            self.assertEqual(run_junit(self.repo,image='fake').status,'PASSED')
            cmd=run.call_args.args[0]; self.assertEqual(cmd[-1],'execute'); self.assertIn('--network',cmd); self.assertIn('--read-only',cmd)
            self.assertTrue(any(x.endswith('target=/workspace,readonly') for x in cmd))
            proc.stdout='[         0 tests successful      ]'; self.assertEqual(run_junit(self.repo,image='fake').status,'BLOCKED')
            self.assertEqual(run_junit(self.repo,image='fake',collect_only=True).status,'PASSED'); self.assertEqual(run.call_args.args[0][-1],'discover')
            proc.returncode=3; self.assertEqual(run_junit(self.repo,image='fake').status,'COMPILE_ERROR')
            proc.returncode=1; self.assertEqual(run_junit(self.repo,image='fake').status,'FAILED')
            proc.returncode=2; self.assertEqual(run_junit(self.repo,image='fake').status,'BLOCKED')
        with self.assertRaises(ValueError): run_junit(self.repo,image='fake',test_id='invalid')
    def test_mocked_java_full_workflow(self):
        calls=[]; before=(self.repo/MAIN).read_bytes()
        def fake_runner(workspace,*,image,test_id=None,collect_only=False):
            calls.append((image,test_id,collect_only))
            if collect_only: return TestResult('PASSED',0,'4 tests found')
            ok='subtotal >= 50' in (workspace/MAIN).read_text()
            return TestResult('PASSED' if ok else 'FAILED',0 if ok else 1,'4 tests passed' if ok else 'atThreshold expected 0 but was 5')
        args=argparse.Namespace(repo=str(self.repo),bug='Free shipping threshold',language='java',test=None,model='fake',context=8192,image=None,output=str(self.root/'runs'))
        with patch('bugfixer.coordinator.LocalModel',JavaModel),patch('bugfixer.coordinator.run_junit',fake_runner): report,out=investigate(args)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED'); self.assertEqual(report['language'],'java')
        self.assertEqual(report['attempts'][0]['changed_files'],[MAIN]); self.assertEqual(before,(self.repo/MAIN).read_bytes())
        self.assertEqual(calls,[('bugfixer-junit:local',None,True),('bugfixer-junit:local',None,False),('bugfixer-junit:local',None,False)])
        self.assertTrue((out/'proposed_fix.patch').is_file())

if __name__=='__main__': unittest.main()
