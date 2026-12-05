import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from bugfixer.benchmark import ROOT, score_suite, save_scored_candidate, evaluate
from bugfixer.runner import TestResult

class BenchmarkTests(unittest.TestCase):
    def test_pytest_scores(self):
        self.assertEqual(score_suite(TestResult('FAILED',1,'3 failed, 7 passed in 1.2s'),'python'),dict(passed=7,failed=3,total=10))
        self.assertIsNone(score_suite(TestResult('PASSED',0,'9 passed, 1 skipped in 1.0s'),'python'))
        self.assertIsNone(score_suite(TestResult('BLOCKED',None,'10 passed in 1.2s'),'python'))
    def test_junit_scores(self):
        output='[ 10 tests found ]\n[ 10 tests started ]\n[ 6 tests successful ]\n[ 4 tests failed ]'
        self.assertEqual(score_suite(TestResult('FAILED',1,output),'java'),dict(passed=6,failed=4,total=10))
        self.assertIsNone(score_suite(TestResult('FAILED',1,output.replace('10 tests started','9 tests started')),'java'))
    def test_partial_snapshot_and_independent_evaluation(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); base=ROOT/'benchmark/seeds/CNN'; candidate=root/'candidate'; run=root/'run'; run.mkdir()
            shutil.copytree(base,candidate,ignore=shutil.ignore_patterns('__pycache__','.pytest_cache'))
            shutil.copy2(ROOT/'benchmark/reference/cnn/dataset.py',candidate/'dataset.py')
            report={'language':'python','result':'UNRESOLVED','attempts':[{'number':1}], 'repository':str(base)}
            save_scored_candidate(run,report,base,candidate,['dataset.py'],1,TestResult('FAILED',1,'9 failed, 1 passed in 1.2s'))
            first=(run/'benchmark_candidate.json').read_bytes()
            report['attempts'].append({'number':2})
            save_scored_candidate(run,report,base,candidate,['dataset.py'],2,TestResult('FAILED',1,'10 failed in 1.2s'))
            self.assertEqual(first,(run/'benchmark_candidate.json').read_bytes())
            self.assertFalse(report.get('application_available',False)); self.assertFalse((run/'verified_application.json').exists())
            (run/'report.json').write_text(json.dumps(report))
            def verify(path,lang):
                self.assertEqual((path/'dataset.py').read_bytes(),(candidate/'dataset.py').read_bytes())
                return TestResult('FAILED',1,'9 failed, 1 passed in 1.2s')
            with patch('bugfixer.benchmark.independent_suite',side_effect=verify):
                result=evaluate(run,'CNN')
            self.assertEqual(result['candidate_attempt'],1); self.assertEqual(result['candidate_kind'],'partial'); self.assertEqual(result['independent_score']['passed'],1)
