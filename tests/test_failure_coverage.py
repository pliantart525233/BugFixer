import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from bugfixer.coverage import check_coverage
from bugfixer.autonomous import specialist, Tools
from bugfixer.trace import TraceRecorder
from bugfixer.benchmark import catalog, example_image, benchmark_examples, ROOT

class FailureCoverageTests(unittest.TestCase):
    def test_alternate_schema_and_short_id(self):
        ids=['test_x.py::test_a','test_x.py::test_b']
        finding={'test_id':'test_a','file':'main.py','cause':'wrong boundary','evidence':'line 4 excludes equality'}
        result=check_coverage({'defects':[finding]},ids,{'main.py'})
        self.assertEqual(result['unexplained'],[ids[1]])
        self.assertEqual(check_coverage({'defects':[finding]},[ids[0],'test_y.py::test_a'],{'main.py'})['unexplained'],[ids[0],'test_y.py::test_a'])
        self.assertEqual(check_coverage({'defects':[dict(finding,evidence='')]},ids,{'main.py'})['weak_explanations'],[ids[0]])
    def test_stalled_coverage_is_bounded(self):
        with TemporaryDirectory() as d:
            root=Path(d); (root/'main.py').write_text('x=1')
            class Model:
                context=8192
                n=0
                def ask(self,*a):
                    self.n+=1
                    return {'action':'finish','result':{'cause':'incomplete hypothesis'}}
            m=Model(); tools=Tools(root,TraceRecorder(root),None,'fake','python',settings={'diagnosis_actions':12,'failure_coverage':True})
            result=specialist(m,tools.trace,'DiagnosisAgent',tools,'diagnose',{'observed_failure_ids':['test_a']},'')
            self.assertEqual(m.n,3); self.assertEqual(result['coverage_check']['unexplained'],['test_a'])
    def test_catalog_and_images(self):
        self.assertEqual(len(catalog()),2)
        self.assertEqual(len({r['id'] for r in catalog()}),2)
        self.assertEqual(sum(r['test_count'] for r in catalog()),20)
        for row in benchmark_examples():
            p=Path(row['repo']); self.assertTrue(p.is_dir()); self.assertEqual(example_image(p),'bugfixer-cnn:local' if row['language']=='python' else 'bugfixer-scheduler:local')
            self.assertFalse(any(x.name.startswith('Independent') or x.name=='test_independent.py' for x in p.rglob('*')))
        self.assertIsNone(example_image(ROOT/'examples/broken_tax'))
