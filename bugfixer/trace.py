# Functions for recording the events during an investigation

"""Durable, local-only audit trail of model I/O, test actions and decisions.

This records observable events, not an inferred reconstruction of hidden reasoning.
An Ollama model may separately provide a `message.thinking` field, stored verbatim.
"""
# Imports
from datetime import datetime, timezone
import json
from pathlib import Path
import time


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class TraceRecorder:
    def __init__(self, run_dir: Path, *, verbose: bool = False):
        self.path = run_dir / "trace.jsonl"
        self.events: list[dict] = []
        self.started = time.perf_counter()
        self.verbose = verbose
        self.on_change = None

    def log(self, agent: str, kind: str, title: str, *, details=None, status: str = "INFO") -> dict:
        event = {
            "sequence": len(self.events) + 1,
            "timestamp": utc_now(),
            "elapsed_seconds": round(time.perf_counter() - self.started, 3),
            "agent": agent,
            "kind": kind,
            "status": status,
            "title": title,
            "details": details if details is not None else {},
        }
        self.events.append(event)
        with self.path.open("a", encoding="utf-8") as trace_file:
            trace_file.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
        # Only announce milestones, never dump potentially sensitive prompts to terminal.
        milestones = {"tool.test.finish", "agent.started", "agent.finding", "agent.proposal",
                      "tool.patch", "tool.patch.error", "tool.request", "tool.result", "policy.rejected", "workflow.review", "workflow.retry",
                      "workflow.stopped", "workflow.error", "run.completed"}
        if self.verbose and kind in milestones:
            print(f'[{event["elapsed_seconds"]:6.1f}s] {agent}: {title}', flush=True)
        if self.on_change is not None:
            try:
                self.on_change(event)
            except OSError as exc:
                # A locked live HTML preview must never stop tests or model execution.
                print(f"Live inspector update skipped: {exc}", flush=True)
        return event


def read_trace(run_dir: Path) -> list[dict]:
    path = run_dir / "trace.jsonl"
    if not path.exists():
        return []
    results = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            results.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return results
