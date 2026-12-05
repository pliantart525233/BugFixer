"""Regression checks for agent tools. No external model or Docker required."""
import argparse
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from bugfixer.autonomous import Tools, diagnose, specialist
from bugfixer.coverage import failure_details, evidence_summary
from bugfixer.coordinator import investigate, record_review
from bugfixer.trace import TraceRecorder
from bugfixer.runner import TestResult
from bugfixer.benchmark import ROOT


class WorkflowToolTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.repo=self.root/'repo'; self.repo.mkdir()
        self.trace=TraceRecorder(self.root)

    def test_paginate_and_cache_large_read(self):
        (self.repo/'long.py').write_text(''.join(f'x{i}={i}\n' for i in range(250)))
        t=Tools(self.repo,self.trace,None,'fake')
        p=t.invoke('DiagnosisAgent','read_file',{'path':'long.py','start_line':1,'end_line':250})
        self.assertEqual((p['start_line'],p['end_line'],p['next_start_line']),(1,120,121))
        self.assertTrue(p['truncated']);self.assertFalse(p['cached'])
        self.assertTrue(t.invoke('DiagnosisAgent','read_file',{'path':'long.py','start_line':1,'end_line':999})['cached'])
        p2=t.invoke('DiagnosisAgent','read_file',{'path':'long.py','start_line':121,'end_line':250})
        self.assertEqual(p2['end_line'],240);self.assertEqual(p2['next_start_line'],241)
        self.assertIn('x120=120',p2['content'])
        with self.assertRaises(ValueError):t.invoke('DiagnosisAgent','read_file',{'path':'../secret.py','end_line':1000})

    def test_long_source_line_does_not_skip_later_lines(self):
        (self.repo/'long.py').write_text('#'+('a'*6000)+'\nx=1\n')
        t=Tools(self.repo,self.trace,None,'fake')
        page=t.invoke('RepairAgent','read_file',{'path':'long.py','end_line':200})
        self.assertLessEqual(len(page['content']),4500);self.assertEqual(page['next_start_line'],2)
        self.assertEqual(t.invoke('RepairAgent','read_file',{'path':'long.py','start_line':2,'end_line':200})['content'],'x=1\n')

    def test_grouped_diagnosis_accounts_for_all_ids(self):
        (self.repo/'main.py').write_text('x=1\n')
        ids=[f'test_x.py::test_{i}' for i in range(10)]
        groups=[]
        class Model:
            context=8192
            def ask(self,system,payload):
                group=payload['observed_failure_ids']
                if not payload['previous_tool_results']:
                    groups.append(tuple(group))
                    return {'action':'read_file','arguments':{'path':'main.py','end_line':500}}
                return {'action':'finish','result':{'cause':'test-specific hypotheses','failure_coverage':[{'test_id':x,'file':'main.py','cause':'wrong value','evidence':'x=1'} for x in group]}}
        t=Tools(self.repo,self.trace,None,'fake',settings={'failure_coverage':True,'diagnosis_actions':3})
        r=diagnose(Model(),self.trace,t,'diagnose',{'observed_failure_ids':ids,'test_output':'failures','failure_details':[{'test_id':i,'assertion':'wrong'} for i in ids]},'')
        self.assertEqual([i for g in groups for i in g],ids)
        self.assertEqual(len(groups),4);self.assertEqual(r['coverage_check']['unexplained'],[])

    def test_failure_summaries_preserve_all_assertions(self):
        output='\n'.join(f'_____ test_{i} _____\n> assert a == b\nE AssertionError: expected {i}, got -1\n' for i in range(10))+'\n'+'\n'.join(f'FAILED test_x.py::test_{i} - AssertionError' for i in range(10))+'\n10 failed in 1.0s\n'
        details=failure_details(output,'python');self.assertEqual(len(details),10)
        self.assertIn('expected 0',details[0]['assertion']);self.assertIn('expected 9',details[-1]['assertion'])
        summary=evidence_summary(output,'python');self.assertIn('test_x.py::test_0',summary);self.assertIn('test_x.py::test_9',summary)
        j=' +-- fifo() [X] expected: <[C, B]> but was: <[B, C]>\n  JUnit Jupiter:SchedulerTest:fifo()\n    => AssertionFailedError\n'
        self.assertIn('expected: <[C, B]>',failure_details(j,'java')[0]['assertion'])

    def test_named_tool_schema_and_retained_source(self):
        (self.repo/'main.py').write_text('x=1\n')
        t=Tools(self.repo,self.trace,None,'fake',settings={'diagnosis_actions':2,'failure_coverage':False})
        class Reader:
            context=8192
            def ask(self,system,payload):
                if not payload['previous_tool_results']: return {'action':'tool_name','tool_name':'read_file','path':'main.py'}
                return {'action':'finish','result':{'cause':'wrong value'}}
        specialist(Reader(),self.trace,'DiagnosisAgent',t,'diagnose',{},'')
        self.assertIn('main.py',[p['file'] for p in t.evidence_pages.values()])
        test=self
        class Repair:
            context=8192
            def ask(self,system,payload):
                test.assertIn('x=1',payload['retained_source_excerpts'][0]['content'])
                return {'action':'finish','result':{'edits':[{'file':'main.py','old':'x=1','new':'x=2'}]}}
        specialist(Repair(),self.trace,'RepairAgent',t,'repair',{},'')

    def test_fresh_benchmark_workspace_isolated_even_after_previous_edit(self):
        # An earlier acceptance may have modified an example. Start from the separate pristine seed anyway.
        example=self.root/'example';shutil.copytree(ROOT/'benchmark/seeds/CNN',example)
        (example/'dataset.py').write_text('# previously repaired or changed\n')
        initial=(example/'dataset.py').read_bytes()
        args=argparse.Namespace(repo=str(example),bug='CNN failure',language='python',test=None,model='fake',context=8192,image='bugfixer-cnn:local',output=str(self.root/'runs'),fresh_benchmark=True)
        with patch('bugfixer.benchmark.example_id',return_value='CNN'),patch('bugfixer.coordinator.run_autonomous') as auto:
            def inspect(args,report,run_dir,baseline,trace,model,test):
                self.assertEqual((baseline/'dataset.py').read_bytes(),(ROOT/'benchmark/seeds/CNN/dataset.py').read_bytes())
                report['result']='UNCONFIRMED'
            auto.side_effect=inspect
            report,run=investigate(args)
        self.assertTrue(report['benchmark_fresh_copy']);self.assertEqual(Path(report['repository']),run/'benchmark_workspace')
        self.assertEqual((example/'dataset.py').read_bytes(),initial)
        self.assertEqual((run/'benchmark_workspace/dataset.py').read_bytes(),(ROOT/'benchmark/seeds/CNN/dataset.py').read_bytes())

    def test_repair_generated_probe_before_freezing(self):
        from test_adaptive import Model
        (self.repo/'fees.py').write_text('def total(a,b): return a-b\n')
        args=argparse.Namespace(repo=str(self.repo),bug='total must add fee',language='auto',profile=None,test=None,model='fake',context=8192,image=None,output=str(self.root/'runs'))
        class Correcting(Model):
            def ask(self,system,payload):
                if 'You are ReproductionAgent' in system and 'Inspect source and environment' in system:
                    return {'action':'finish','result':{'analysis':'wrong sign','probe_kind':'python','probe_code':'assert total(10,2)==12','source_files':['fees.py'],'expected_behavior':'12'}}
                return super().ask(system,payload)
        args.model_factory=lambda trace:Correcting()
        probes=[]
        def fake(root,probe_dir,kind,refs,**kw):
            code=(probe_dir/'reproduce.py').read_text();probes.append(code)
            if 'from fees import total' not in code:return TestResult('BLOCKED',11,'NameError: total is not defined')
            ok='a+b' in (root/'fees.py').read_text()
            return TestResult('PASSED' if ok else 'FAILED',0 if ok else 10,'passed' if ok else 'AssertionError')
        with patch('bugfixer.adaptive.run_probe',fake): report,out=investigate(args)
        self.assertEqual(report['result'],'TESTS_PASSED_REVIEW_REQUIRED');self.assertEqual(len(probes),3);self.assertEqual(probes[1],probes[2]);self.assertEqual(len(report['probe_generation_errors']),1)
        self.assertEqual(len(report['attempts']),1)

if __name__=='__main__': unittest.main()
