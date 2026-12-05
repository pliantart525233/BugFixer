import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from bugfixer.application import save_verified
from bugfixer.autonomous import apply_edits
from bugfixer.coordinator import record_review
from bugfixer.trace import TraceRecorder
from bugfixer.workspace import WorkspaceError

class ApplicationTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup); root=Path(t.name)
        self.repo=root/'repo'; self.repo.mkdir()
        (self.repo/'a.py').write_text('x=1\n'); (self.repo/'b.py').write_text('y=1\n'); (self.repo/'test_a.py').write_text('assert True\n')
        self.baseline=root/'baseline'; self.candidate=root/'candidate'; shutil.copytree(self.repo,self.baseline); shutil.copytree(self.repo,self.candidate)
        self.run=root/'run'; self.run.mkdir()
        diff, changed=apply_edits(self.candidate,{'edits':[{'file':'a.py','old':'x=1','new':'x=2'},{'file':'b.py','old':'y=1','new':'y=2'}]})
        (self.run/'proposed_fix.patch').write_text(diff)
        self.report={'repository':str(self.repo),'language':'python','result':'TESTS_PASSED_REVIEW_REQUIRED','decision':'NOT_REVIEWED','attempts':[], 'proposed_patch':str(self.run/'proposed_fix.patch')}
        save_verified(self.run,self.report,self.baseline,self.candidate,changed)
    def test_accept_writes_exact_verified_files_and_backups(self):
        record_review(self.run,self.report,'a')
        self.assertEqual(self.report['decision'],'APPLIED_TO_ORIGINAL')
        for name in ('a.py','b.py'):
            self.assertEqual((self.repo/name).read_bytes(),(self.candidate/name).read_bytes())
            self.assertEqual((self.run/'original_backup'/name).read_bytes(),(self.baseline/name).read_bytes())
        self.assertEqual((self.repo/'test_a.py').read_bytes(),(self.baseline/'test_a.py').read_bytes())
        with self.assertRaises(ValueError): record_review(self.run,self.report,'a')
    def test_reject_preserves_original(self):
        record_review(self.run,self.report,'r'); self.assertEqual(self.report['decision'],'REJECTED'); self.assertEqual((self.repo/'a.py').read_text(),'x=1\n')
    def test_stale_source_or_tests_rejected(self):
        (self.repo/'test_a.py').write_text('assert False\n')
        with self.assertRaisesRegex(WorkspaceError,'changed since'): record_review(self.run,self.report,'a')
        self.assertEqual((self.repo/'a.py').read_text(),'x=1\n')
    def test_modified_patch_rejected(self):
        (self.run/'proposed_fix.patch').write_text('changed')
        with self.assertRaisesRegex(WorkspaceError,'Patch changed'): record_review(self.run,self.report,'a')
        self.assertEqual((self.repo/'a.py').read_text(),'x=1\n')
    def test_live_view_error_is_not_fatal(self):
        trace=TraceRecorder(self.run)
        def broken(_): raise PermissionError('Windows lock')
        trace.on_change=broken
        trace.log('System','tool.test.start','Test start')
        self.assertIn('Test start',(self.run/'trace.jsonl').read_text())
    def test_failed_replace_rolls_back(self):
        original=Path.replace
        def fail_second(p,target):
            if Path(target)==self.repo/'b.py': raise PermissionError('locked')
            return original(p,target)
        with patch.object(Path,'replace',fail_second):
            with self.assertRaises(PermissionError): record_review(self.run,self.report,'a')
        self.assertEqual((self.repo/'a.py').read_text(),'x=1\n'); self.assertEqual((self.repo/'b.py').read_text(),'y=1\n')
