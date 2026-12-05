import argparse
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from bugfixer.adaptive import auto_profile, run_probe, validate_probe, AdaptiveTools
from bugfixer.autonomous import apply_edits
from bugfixer.coordinator import investigate, record_review
from bugfixer.runner import TestResult
from bugfixer.bundle import included_files

class Model:
    context=8192
    def __init__(self, *, static=False): self.static=static
    def ask(self,system,payload):
        if 'You are ManagerAgent' in system: return {'next_agent':payload['allowed_next_agents'][0],'focus':'inspect evidence'}
        if 'Assess whether actual assertion failure' in system: return {'matches_bug':True,'analysis':'incorrect total'}
        if 'You are ReproductionAgent' in system:
            return {'action':'finish','result':{'analysis':'wrong sign','probe_kind':None if self.static else 'python','probe_code':'from fees import total\nassert total(10, 2) == 12','source_files':['fees.py'],'expected_behavior':'12'}}
        if 'You are DiagnosisAgent' in system: return {'action':'finish','result':{'cause':'subtracts fee instead of adding'}}
        return {'action':'finish','result':{'edits':[{'file':'fees.py','old':'a-b','new':'a+b'}]}}

class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.repo=self.root/'repo';self.repo.mkdir();(self.repo/'fees.py').write_text('def total(a,b): return a-b\n')
    def args(self,static=False):
        return argparse.Namespace(repo=str(self.repo),bug='total must add fee',language='auto',profile=None,test=None,model='fake',model_factory=lambda trace:Model(static=static),context=8192,image=None,output=str(self.root/'runs'))
    def test_frozen_probe_and_application(self):
        calls=[]
        def fake(root,probe_dir,kind,refs,**kw):
            calls.append((probe_dir, (probe_dir/'reproduce.py').read_bytes()))
            passed='a+b' in (root/'fees.py').read_text()
            return TestResult('PASSED' if passed else 'FAILED',0 if passed else 10,'assertion passed' if passed else 'AssertionError: wrong total')
        with patch('bugfixer.adaptive.run_probe',fake): report,out=investigate(self.args())
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED');self.assertEqual(report['verification']['method'],'generated_probe');self.assertEqual(len(calls),2);self.assertEqual(calls[0],calls[1]);self.assertEqual(report['reproduction_status'],'REPRODUCED_GENERATED_PROBE')
        self.assertIn('reproduction_probe/reproduce.py',dict(included_files(out)))
        self.assertIn('a-b',(self.repo/'fees.py').read_text());record_review(out,report,'a');self.assertIn('a+b',(self.repo/'fees.py').read_text())
    def test_static_manual_only(self):
        report,out=investigate(self.args(static=True));self.assertEqual(report['result'],'UNVERIFIED_REVIEW_REQUIRED');self.assertFalse(report['application_available']);record_review(out,report,'a');self.assertEqual(report['decision'],'ACCEPTED_FOR_MANUAL_APPLICATION');self.assertIn('a-b',(self.repo/'fees.py').read_text())
    def test_blocked_probe_is_not_verified(self):
        with patch('bugfixer.adaptive.run_probe',return_value=TestResult('BLOCKED',11,'ModuleNotFoundError')): report,out=investigate(self.args())
        self.assertEqual(report['result'],'UNVERIFIED_REVIEW_REQUIRED');self.assertFalse(report['application_available'])
    def test_probe_container_security_and_classification(self):
        with patch('bugfixer.adaptive.subprocess.run') as run:
            p=run.return_value;p.returncode=10;p.stdout='BUGFIXER_PROBE_ASSERTION_FAILED';p.stderr=''
            self.assertEqual(run_probe(self.repo,self.root,'python',['fees.py']).status,'FAILED')
            cmd=run.call_args.args[0];self.assertIn('--read-only',cmd);self.assertIn('none',cmd);self.assertIn('--pull',cmd);self.assertIn('never',cmd);self.assertEqual(sum('readonly' in x for x in cmd),2)
            p.returncode=0;p.stdout='';self.assertEqual(run_probe(self.repo,self.root,'python',['fees.py']).status,'BLOCKED')
            p.stdout='BUGFIXER_PROBE_COMPLETED';self.assertEqual(run_probe(self.repo,self.root,'python',['fees.py']).status,'PASSED')
            p.returncode=11;self.assertEqual(run_probe(self.repo,self.root,'java',['A.java']).status,'BLOCKED')
    def test_notebook_cell_and_protected_files(self):
        nb={'cells':[{'cell_type':'code','source':['x=1\n'],'outputs':[],'metadata':{}},{'cell_type':'markdown','source':['hello'],'metadata':{}}],'metadata':{},'nbformat':4,'nbformat_minor':5}
        (self.repo/'model.ipynb').write_text(json.dumps(nb));(self.repo/'test_fees.py').write_text('assert True');(self.repo/'secret.py').write_text('secret=1');(self.repo/'package.json').write_text('{}')
        profile=auto_profile(self.repo);self.assertEqual(profile['editable_files'],['fees.py','model.ipynb'])
        tools=AdaptiveTools(self.repo,None,None,None,'custom',profile);self.assertNotIn('secret.py',tools.files)
        self.assertEqual(tools.invoke('DiagnosisAgent','read_notebook',{'path':'model.ipynb','cell':0})['content'],'x=1\n')
        apply_edits(self.repo,{'edits':[{'file':'model.ipynb','cell':0,'old':'x=1','new':'x=2'}]},'custom',profile)
        self.assertEqual(json.loads((self.repo/'model.ipynb').read_text())['cells'][0]['source'],['x=2\n'])
        with self.assertRaises(ValueError):apply_edits(self.repo,{'edits':[{'file':'model.ipynb','cell':1,'old':'hello','new':'bye'}]},'custom',profile)
        with self.assertRaises(ValueError):apply_edits(self.repo,{'edits':[{'file':'test_fees.py','old':'True','new':'False'}]},'custom',profile)
    def test_reject_invalid_probe(self):
        for code in ('print(1)','assert (',''):
            with self.assertRaises((ValueError,SyntaxError)):validate_probe({'probe_kind':'python','probe_code':code,'source_files':['fees.py']},['fees.py'])
