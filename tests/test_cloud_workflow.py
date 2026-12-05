"""Regression coverage for the actual ChatGPT adapter through all four stages.
Provider responses and Docker test outcomes are simulated; no account needed.
"""
import json
import shutil
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch
from bugfixer.chatgpt import ChatGPTModel
from bugfixer.coordinator import investigate
from bugfixer.runner import TestResult

class CloudWorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name); self.repo=self.root/'repo'
        shutil.copytree(Path(__file__).resolve().parents[1]/'examples'/'broken_tax',self.repo)
        self.original=(self.repo/'math_ops.py').read_bytes()
        self.session=type('Session',(),{'access':lambda self:'fake-private-credential'})()
        self.args=Namespace(repo=str(self.repo),bug='Tax should be added',test=None,language='python',model='gpt-test',context=12288,image='fake',output=str(self.root/'runs'),provider='chatgpt',thinking=False,failure_coverage=False,model_factory=lambda trace:ChatGPTModel('gpt-test',self.session,trace,context=12288))
    def test_provider_context(self):
        self.assertEqual(ChatGPTModel('gpt-test',self.session).context,8192)
        self.assertEqual(ChatGPTModel('gpt-test',self.session,context=12288).context,12288)
        with self.assertRaises(ValueError): ChatGPTModel('gpt-test',self.session,context=0)
    def test_complete_cloud_workflow(self):
        responses=[]
        def send(token,body):
            self.assertEqual(token,'fake-private-credential')
            system=body['instructions']; data=json.loads(body['input'][0]['content'])
            if 'You are ManagerAgent' in system:
                role='ManagerAgent'; reply={'next_agent':data['allowed_next_agents'][0],'focus':'Investigate evidence','reason':'Required stage'}
            elif 'You are ReproductionAgent' in system:
                role='ReproductionAgent'; reply=({'action':'run_test','arguments':{'test_id':None}} if role not in responses else {'action':'finish','result':{'analysis':'Wrong arithmetic','matches_bug':True,'matched_test_id':None}})
            elif 'You are DiagnosisAgent' in system:
                role='DiagnosisAgent'; reply=({'action':'read_file','arguments':{'path':'math_ops.py'}} if role not in responses else {'action':'finish','result':{'cause':'Tax subtracted','file':'math_ops.py','evidence':'actual source'}})
            else:
                role='RepairAgent'; reply={'action':'finish','result':{'edits':[{'file':'math_ops.py','old':'price - price * tax_rate','new':'price + price * tax_rate'}]}}
            responses.append(role)
            return json.dumps(reply),{'input_tokens':100,'output_tokens':30}
        def fake_tests(workspace,*,image,test_id=None,collect_only=False):
            if collect_only: return TestResult('PASSED',0,'test_math_ops.py::test_total_with_tax\ntest_math_ops.py::test_zero_tax\n2 tests collected')
            ok='price + price * tax_rate' in (workspace/'math_ops.py').read_text()
            return TestResult('PASSED' if ok else 'FAILED',0 if ok else 1,'2 passed' if ok else 'FAILED test_math_ops.py::test_total_with_tax\n1 failed, 1 passed')
        with patch('bugfixer.chatgpt.stream_response',side_effect=send),patch('bugfixer.coordinator.run_pytest',side_effect=fake_tests):
            report,out=investigate(self.args)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED',report)
        self.assertEqual(report['context'],12288)
        self.assertEqual(set(responses),{'ManagerAgent','ReproductionAgent','DiagnosisAgent','RepairAgent'})
        self.assertEqual(len(report['attempts']),1)
        self.assertEqual((self.repo/'math_ops.py').read_bytes(),self.original)
        self.assertNotIn('fake-private-credential',(out/'trace.jsonl').read_text())
    def test_unexpected_error_is_saved_without_sensitive_text(self):
        with patch('bugfixer.coordinator.run_autonomous',side_effect=AttributeError('fake-private-credential')):
            report,out=investigate(self.args)
        self.assertEqual(report['result'],'BLOCKED_INTERNAL_ERROR')
        self.assertEqual(report['internal_error']['type'],'AttributeError')
        self.assertFalse(report['application_available'])
        self.assertIn('workflow.error',(out/'trace.jsonl').read_text())
        self.assertNotIn('fake-private-credential',(out/'report.json').read_text())
        self.assertNotIn('fake-private-credential',(out/'trace.jsonl').read_text())
        self.assertEqual((self.repo/'math_ops.py').read_bytes(),self.original)
