"""Inspector, model I/O trace, and legacy report compatibility tests."""
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from bugfixer.llm import LocalModel
from bugfixer.trace import TraceRecorder, read_trace
from bugfixer.viewer import generate


class InMemoryResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class InspectorTests(unittest.TestCase):
    def test_local_model_traces_prompt_thinking_and_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            run_dir = Path(folder)
            trace = TraceRecorder(run_dir)
            response = {"message": {"content": '{"cause":"subtraction"}',
                                    "thinking": "I examined the failing assertion and code."},
                        "total_duration": 25000000, "prompt_eval_count": 30, "eval_count": 20}
            response_bytes = json.dumps(response).encode()
            model = LocalModel("qwen3.5:4b-q4_K_M", trace=trace, thinking=True)
            def fake_open(request, timeout):
                self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
                sent = json.loads(request.data)
                self.assertTrue(sent["think"])
                self.assertEqual(sent["options"]["num_ctx"], 8192)
                self.assertIn("private-example", sent["messages"][1]["content"])
                return InMemoryResponse(response_bytes)
            with patch("bugfixer.llm.urlopen", fake_open):
                result = model.ask("You are DiagnosisAgent.", {"report": "private-example"})
            self.assertEqual(result["cause"], "subtraction")
            events = read_trace(run_dir)
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0]["agent"], "DiagnosisAgent")
            self.assertEqual(events[0]["details"]["user_payload"]["report"], "private-example")
            self.assertEqual(events[1]["details"]["model_thinking"], "I examined the failing assertion and code.")
            self.assertEqual(events[1]["details"]["timing"]["output_tokens"], 20)

    def test_dashboard_escapes_repo_contents(self):
        with tempfile.TemporaryDirectory() as folder:
            run_dir = Path(folder)
            recorder = TraceRecorder(run_dir)
            recorder.log("DiagnosisAgent", "model.response", "Result", details={
                "model_thinking": "<script>window.bad=true</script>",
                "raw_content": "</pre><img src=x onerror=alert(1)>"}, status="DONE")
            report = {"repository": "unsafe", "model": "qwen3.5", "result": "UNRESOLVED",
                      "bug_report": "A test", "attempts": []}
            html = generate(run_dir, report).read_text(encoding="utf-8")
            self.assertIn("&lt;script&gt;window.bad=true&lt;/script&gt;", html)
            self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html)
            self.assertNotIn("<script>window.bad=true</script>", html)
            self.assertIn("Model-provided reasoning text (when available)", html)

    def test_legacy_report_fallback_does_not_invent_prompts(self):
        with tempfile.TemporaryDirectory() as folder:
            run_dir = Path(folder)
            data = {"repository": "example", "model": "legacy", "result": "TESTS_PASSED_REVIEW_REQUIRED",
                    "reproduction_agent": {"analysis": "Observed failure"},
                    "diagnosis_agent": {"cause": "Incorrect operator"},
                    "attempts": [{"number": 1, "repair_agent": {"reason": "Fixed operator"}}]}
            (run_dir / "report.json").write_text(json.dumps(data))
            html = generate(run_dir).read_text(encoding="utf-8")
            self.assertIn("legacy report", html.lower())
            self.assertIn("cannot be recovered retroactively", html)
            self.assertIn("Incorrect operator", html)


if __name__ == "__main__":
    unittest.main()
