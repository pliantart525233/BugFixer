"""End-to-end workflow without Docker/Ollama; a live hardware check is still needed."""
import argparse
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bugfixer.coordinator import investigate
from bugfixer.runner import TestResult


class FakeModel:
    def __init__(self, model, context, trace=None, thinking=True):
        self.context = context

    def ask(self, system, payload):
        if "You are ManagerAgent" in system:
            return {"next_agent": payload["allowed_next_agents"][0], "focus": "Inspect test evidence", "reason": "Continue"}
        if "You are ReproductionAgent" in system:
            return {"action": "finish", "result": {"analysis": "Tax test fails", "matches_bug": True, "suspected_files": ["math_ops.py"]}}
        if "You are DiagnosisAgent" in system:
            return {"action": "finish", "result": {"cause": "Subtracts tax", "file": "math_ops.py", "evidence": "90 != 110", "confidence": "high"}}
        return {"action": "finish", "result": {"edits": [{"file": "math_ops.py", "old": "return price - price * tax_rate", "new": "return price + price * tax_rate"}], "reason": "Tax increases total"}}


def fake_tests(workspace, *, image, test_id=None, timeout=90):
    contents = (workspace / "math_ops.py").read_text()
    if "return price + price * tax_rate" in contents:
        return TestResult("PASSED", 0, "2 passed")
    return TestResult("FAILED", 1, "test_total_with_tax: expected 110, got 90")


class CoordinatorTests(unittest.TestCase):
    def test_watch_live_regenerates_and_finishes_stable(self):
        import webbrowser
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / "math_ops.py").write_text("def f():\n    return price - price * tax_rate\n")
            (repo / "test_math_ops.py").write_text("def test_tax(): pass\n")
            args = argparse.Namespace(repo=str(repo), bug="tax wrong", test="test_math_ops.py::test_tax",
                                      model="fake", context=8192, image="bugfixer-pytest:local",
                                      output=str(Path(tmp) / "results"), watch_live=True, live_progress=False)
            with patch("bugfixer.coordinator.LocalModel", FakeModel), patch("bugfixer.coordinator.run_pytest", fake_tests), \
                 patch.object(webbrowser, "open") as browser:
                report, output = investigate(args)
            browser.assert_called_once()
            html = (output / "agent_inspector.html").read_text(encoding="utf-8")
            self.assertNotIn('http-equiv="refresh"', html)
            self.assertIn("Execution timeline", html)
            self.assertTrue(report["result"] == "TESTS_PASSED_REVIEW_REQUIRED")

    def test_pipeline_generates_patch_without_changing_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            original = "def total_with_tax(price, tax_rate):\n    return price - price * tax_rate\n"
            (repo / "math_ops.py").write_text(original)
            (repo / "test_math_ops.py").write_text("def test_tax():\n    assert True\n")
            args = argparse.Namespace(repo=str(repo), bug="Tax added incorrectly", test="test_math_ops.py::test_tax",
                                      model="qwen2.5-coder:7b", context=8192,
                                      image="bugfixer-pytest:local", output=str(Path(tmp) / "results"))
            with patch("bugfixer.coordinator.LocalModel", FakeModel), patch("bugfixer.coordinator.run_pytest", fake_tests):
                report, output = investigate(args)
            self.assertEqual(report["result"], "TESTS_PASSED_REVIEW_REQUIRED")
            self.assertEqual(report["decision"], "NOT_REVIEWED")
            self.assertNotIn("version", report)
            self.assertEqual(len(report["attempts"]), 1)
            self.assertIn("+    return price + price * tax_rate", Path(report["proposed_patch"]).read_text())
            self.assertEqual((repo / "math_ops.py").read_text(), original)
            self.assertTrue((output / "agent_inspector.html").is_file())
            self.assertTrue((output / "trace.jsonl").is_file())
            dashboard = (output / "agent_inspector.html").read_text(encoding="utf-8")
            self.assertIn("Tax added incorrectly", dashboard)
            self.assertIn("RepairAgent", dashboard)
            self.assertIn("Execution timeline", dashboard)
            self.assertEqual(json.loads((output / "report.json").read_text())["result"], report["result"])


if __name__ == "__main__":
    unittest.main()
