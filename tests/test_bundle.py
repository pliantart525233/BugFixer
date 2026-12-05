"""Run-export safety and content coverage."""
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from bugfixer.bundle import create_bundle, latest_run
from bugfixer.trace import TraceRecorder
from bugfixer.viewer import generate, render_dashboard, side_by_side_diff


class BundleTests(unittest.TestCase):
    def test_exports_readable_evidence_and_patches(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "20261123-080159-test"
            run.mkdir()
            repo = Path(tmp) / "project"
            repo.mkdir()
            (repo / "math_ops.py").write_text("def total(): pass\n")
            report = {"result": "TESTS_PASSED_REVIEW_REQUIRED", "repository": str(repo),
                      "attempts": [{"number": 1}], "model": "qwen3.5:4b-q4_K_M"}
            (run / "report.json").write_text(json.dumps(report))
            rec = TraceRecorder(run)
            rec.log("DiagnosisAgent", "model.response", "Answer", details={"raw_content": "diagnosis"})
            generate(run, report)
            (run / "attempt-1").mkdir()
            (run / "attempt-1/candidate.patch").write_text("--- a/m.py\n+++ b/m.py\n")
            (run / "proposed_fix.patch").write_text("--- a/m.py\n+++ b/m.py\n")
            (run / "private.keys").write_text("do not include")
            result = create_bundle(run)
            with ZipFile(result) as z:
                files = set(z.namelist())
                self.assertTrue({"report.json", "trace.jsonl", "agent_inspector.html",
                                 "proposed_fix.patch", "attempt-1/candidate.patch",
                                 "manifest.json", "HOW_TO_REVIEW.txt"} <= files)
                self.assertNotIn("private.keys", files)
                self.assertNotIn("source_snapshot/math_ops.py", files)
                manifest = json.loads(z.read("manifest.json"))
                self.assertFalse(manifest["source_included"])
                self.assertIn("DiagnosisAgent", z.read("trace.jsonl").decode())
            self.assertEqual(latest_run(Path(tmp)), run)

    def test_opt_in_source_only_python_excludes_hidden_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            repo = base / "repo"
            (repo / ".git").mkdir(parents=True)
            (repo / ".venv").mkdir()
            (repo / "nested").mkdir()
            (repo / "nested" / "actual.py").write_text("print(42)\n")
            (repo / ".env").write_text("SECRET=password")
            (repo / ".git" / "bad.py").write_text("secret")
            (repo / ".venv" / "bad.py").write_text("secret")
            (repo / "readme.txt").write_text("notes")
            run = base / "run"
            run.mkdir()
            (run / "report.json").write_text(json.dumps({"repository": str(repo)}))
            archive = create_bundle(run, include_source=True)
            with ZipFile(archive) as z:
                names = z.namelist()
                self.assertIn("source_snapshot/nested/actual.py", names)
                self.assertFalse(any("bad.py" in name for name in names))
                self.assertFalse(any(".env" in name for name in names))
                self.assertTrue(json.loads(z.read("manifest.json"))["source_included"])

    def test_dashboard_metrics_and_side_by_side_escape(self):
        trace = [{"agent": "RepairAgent", "kind": "model.response", "details": {
            "model_thinking": "summary", "timing": {"wall_seconds": 2.1,
            "prompt_tokens": 400, "output_tokens": 80}}}]
        html = render_dashboard({"result": "UNRESOLVED", "attempts": []}, trace, live=True)
        self.assertIn('http-equiv="refresh"', html)
        self.assertIn("400 prompt tokens", html)
        self.assertIn("thinking recorded", html)
        self.assertIn('data-stage="RepairAgent"', html)
        diff = "--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-print(1)\n+print('<img src=x onerror=alert(1)>')\n"
        comparison = side_by_side_diff(diff)
        self.assertIn("print(1)", comparison)
        self.assertIn("&lt;img src=x", comparison)
        self.assertNotIn("<img src=x", comparison)


if __name__ == "__main__":
    unittest.main()

class CliReviewTests(unittest.TestCase):
    def test_cli_auto_opens_inspector_and_bundles_after_decision(self):
        import sys
        from unittest.mock import patch
        from bugfixer.coordinator import main
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run"
            run.mkdir()
            (run / "trace.jsonl").write_text('')
            (run / "agent_inspector.html").write_text('<html></html>')
            (run / "proposed_fix.patch").write_text('--- a/x\n+++ b/x\n')
            report = {"result": "TESTS_PASSED_REVIEW_REQUIRED", "proposed_patch": str(run / "proposed_fix.patch"),
                      "attempts": [], "repository": str(run), "decision": "NOT_REVIEWED"}
            (run / "report.json").write_text(json.dumps(report))
            argv = ["bugfixer", "--repo", "some/repo", "--bug", "broken", "--test", "test_math.py::test_a"]
            with patch.object(sys, 'argv', argv), patch('bugfixer.coordinator.investigate', return_value=(report, run)), \
                 patch('bugfixer.coordinator.input', return_value='a'), \
                 patch('bugfixer.coordinator.generate', return_value=run / 'agent_inspector.html'), \
                 patch('webbrowser.open') as open_browser:
                result = main()
            self.assertEqual(result, 0)
            open_browser.assert_called_once()
            self.assertEqual(json.loads((run / "report.json").read_text())['decision'], 'ACCEPTED_FOR_MANUAL_APPLICATION')
            bundle = run / 'BugFixer_Run_Bundle.zip'
            self.assertTrue(bundle.is_file())
            with ZipFile(bundle) as z:
                self.assertEqual(json.loads(z.read('report.json'))['decision'], 'ACCEPTED_FOR_MANUAL_APPLICATION')
