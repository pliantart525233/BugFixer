from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic,sleep
from unittest import TestCase
import json
import re
import zipfile
import shutil
from bugfixer.application import save_verified
from bugfixer.autonomous import apply_edits
from fastapi.testclient import TestClient
from bugfixer.webapp import create_app
from bugfixer.coordinator import write_json
from bugfixer.viewer import generate
from bugfixer.trace import TraceRecorder

RUN='20261127-123456-a1b2c3'

def fake_engine(args,gate=None):
    out=Path(args.output)/RUN; out.mkdir()
    report={'result':'TESTS_PASSED_REVIEW_REQUIRED','decision':'NOT_REVIEWED','repository':args.repo,'model':args.model,'language':'python' if args.language=='auto' else args.language,'bug_report':args.bug,'attempts':[],'workflow_mode':'autonomous','proposed_patch':str(out/'proposed_fix.patch')}
    trace=TraceRecorder(out); trace.log('ManagerAgent','agent.started','Simulated test run')
    generate(out,report,live=True); args.on_run(out)
    if gate is not None: gate.wait(5)
    baseline=out/'baseline'; candidate=out/'candidate'; shutil.copytree(args.repo,baseline); shutil.copytree(args.repo,candidate)
    diff,changed=apply_edits(candidate,{'edits':[{'file':'a.py','old':'x=1','new':'x=2'}]})
    (out/'proposed_fix.patch').write_text(diff,encoding='utf-8')
    save_verified(out,report,baseline,candidate,changed)
    shutil.rmtree(baseline); shutil.rmtree(candidate)
    write_json(out/'report.json',report); generate(out,report)
    return report,out

class WebTests(TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); self.base=Path(self.tmp.name); self.repo=self.base/'repo'; self.repo.mkdir(); (self.repo/'a.py').write_text('x=1')
        self.gate=Event(); self.addCleanup(self.gate.set)
        self.app=create_app(self.base/'runs',engine=lambda a:fake_engine(a,self.gate))
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8765'); self.addCleanup(self.client.close)
        self.data={'repo':str(self.repo),'bug':'incorrect value'}
    def login(self):
        r=self.client.get('/'); self.assertEqual(r.status_code,200)
        self.headers={'X-BugFixer-Token':re.search(r'name="csrf-token" content="([^"]+)"',r.text)[1]}
    def wait_for(self,predicate):
        end=monotonic()+5
        while monotonic()<end:
            s=self.client.get('/api/status').json()
            if predicate(s): return s
            sleep(.02)
        self.fail('Job did not reach expected state')
    def test_session_and_cross_origin_protection(self):
        self.assertEqual(self.client.get('/api/runs').status_code,403); self.login()
        self.assertEqual(self.client.post('/api/runs',json=self.data).status_code,403)
        self.assertEqual(self.client.post('/api/runs',json=self.data,headers={**self.headers,'Origin':'http://evil.invalid'}).status_code,403)
        self.assertEqual(self.client.get('/',headers={'Host':'evil.invalid'}).status_code,400)
        self.assertNotIn('version', self.client.get('/api/config').json())
        self.assertNotIn('id="version"', self.client.get('/').text)
    def test_launch_live_review_bundle_history(self):
        self.login(); result=self.client.post('/api/runs',json=self.data,headers=self.headers); self.assertEqual(result.status_code,202)
        self.wait_for(lambda s:s['run_id']==RUN)
        self.assertEqual(self.client.get(f'/api/runs/{RUN}').json()['result'],'RUNNING')
        page=self.client.get(f'/api/runs/{RUN}/inspector'); self.assertEqual(page.status_code,200); self.assertIn('Simulated test run',page.text)
        self.assertEqual(self.client.post('/api/runs',json=self.data,headers=self.headers).status_code,409)
        self.assertEqual(self.client.post(f'/api/runs/{RUN}/review',json={'decision':'a'},headers=self.headers).status_code,409)
        self.gate.set(); self.wait_for(lambda s:s['state']=='finished')
        self.assertEqual(self.client.get('/api/runs').json()[0]['id'],RUN)
        details=self.client.get(f'/api/runs/{RUN}').json(); self.assertTrue(details['application_available']); self.assertIn('+x=2',details['patch_text'])
        reviewed=self.client.post(f'/api/runs/{RUN}/review',json={'decision':'a'},headers=self.headers)
        self.assertEqual(reviewed.status_code,200); self.assertEqual(reviewed.json()['decision'],'APPLIED_TO_ORIGINAL')
        bundle=self.client.get(f'/api/runs/{RUN}/download/bundle'); self.assertEqual(bundle.status_code,200)
        import io
        with zipfile.ZipFile(io.BytesIO(bundle.content)) as z: self.assertEqual(json.loads(z.read('report.json'))['decision'],'APPLIED_TO_ORIGINAL')
        self.assertEqual((self.repo/'a.py').read_text(),'x=2')
    def test_validation_and_download_allowlist(self):
        self.login()
        for payload in ({**self.data,'context':999999},{**self.data,'repo':str(self.base)},{**self.data,'language':'java','test':'test_a.py'},{**self.data,'bug':'   '},{**self.data,'repo':str(self.base/'missing')}):
            self.assertEqual(self.client.post('/api/runs',json=payload,headers=self.headers).status_code,422)
        self.assertEqual(self.client.get('/api/runs/unknown/inspector').status_code,404)
        self.assertIn(self.client.get(f'/api/runs/{RUN}/download/secret').status_code,(404,422))
    def test_new_settings_and_detection(self):
        self.login()
        self.assertEqual(self.client.post("/api/detect",json={"repo":str(self.repo)},headers=self.headers).json()["suggested_profile"],"custom")
        for extra in ({"max_attempts":21},{"diagnosis_actions":0},{"language":"custom"}):
            self.assertEqual(self.client.post("/api/runs",json={**self.data,**extra},headers=self.headers).status_code,422)
    def test_auto_mode_without_profile_is_accepted(self):
        self.login()
        result=self.client.post('/api/runs',json={**self.data,'language':'auto','profile':None},headers=self.headers)
        self.assertEqual(result.status_code,202)
        self.gate.set()
        self.wait_for(lambda s:s['state']=='finished')

    def test_worker_error_reported(self):
        def broken(args): raise RuntimeError('simulated error')
        with TestClient(create_app(self.base/'other',engine=broken),base_url='http://127.0.0.1:8765') as c:
            t=re.search(r'name="csrf-token" content="([^"]+)"',c.get('/').text)[1]
            self.assertEqual(c.post('/api/runs',json=self.data,headers={'X-BugFixer-Token':t}).status_code,202)
            for _ in range(100):
                s=c.get('/api/status').json()
                if s['state']=='error': break
                sleep(.02)
            self.assertEqual(s['state'],'error'); self.assertIn('simulated error',s['error'])
