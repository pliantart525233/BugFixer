# Functions for coordinating an investigation and reviewing the results

"""Coordinates investigations and human review."""
# Imports
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
import uuid
import time
import traceback

from .autonomous import run_autonomous
from .adaptive import run_adaptive
from .application import apply_verified
from .bundle import create_bundle
from .llm import LocalModel, OllamaError
from .runner import run_pytest, run_junit, run_custom, validate_test_id
from .profiles import detect, validate_profile, read_profile, limits, DEFAULTS
from .trace import TraceRecorder
from .viewer import generate
from .workspace import prepare_copy, write_text_atomic, WorkspaceError


def write_json(path: Path, data: dict):
    write_text_atomic(path, json.dumps(data, indent=2, ensure_ascii=False))


def traced_test(trace: TraceRecorder, workspace: Path, *, image: str, test_id=None, description: str, collect_only=False, agent="System", language="python", profile=None):
    trace.log(agent, "tool.test.start", f"Started {description}", details={
        "workspace": str(workspace), "image": image,
        "test_id": test_id, "tool": "docker / " + ("JUnit" if language == "java" else "custom" if language == "custom" else "pytest"), "collect_only": collect_only,
    })
    runner = {"python": run_pytest, "java": run_junit, "custom": run_custom}[language]
    options = {"image": image, "test_id": test_id}
    if collect_only:
        options["collect_only"] = True
    if language == "custom":
        options["profile"] = profile
    result = runner(workspace, **options)
    trace.log(agent, "tool.test.finish", f"Finished {description}: {result.status}", details={
        **result.to_dict(), "description": description, "test_id": test_id, "collect_only": collect_only,
    }, status=result.status)
    return result


def investigate(args) -> tuple[dict, Path]:
    language = getattr(args, "language", "python")
    settings = limits(args)
    source = Path(args.repo).expanduser().resolve(strict=True)
    detected = detect(source)
    automatic = language == "auto"
    if automatic:
        language = detected['suggested_profile']
        if language == "custom" and not getattr(args, "profile", None):
            language = "adaptive"
        if args.test:
            language = "python"
    args.language = language
    profile = getattr(args, 'profile', None)
    if language == 'custom':
        if not profile:
            raise WorkspaceError('This repository requires a developer-approved custom execution profile (image, test command, editable files).')
        profile = validate_profile(profile)
        args.profile = profile
        if getattr(args, 'image', None) and args.image != profile['image']:
            raise WorkspaceError('Custom image must match approved profile')
        args.image = profile['image']
    if language not in ("python", "java", "custom", "adaptive"):
        raise WorkspaceError("Unsupported language")
    if language != "python" and args.test:
        raise WorkspaceError("Java and custom profiles require full-suite mode (omit --test)")
    args.adaptive_image = getattr(args, "image", None) if language == "adaptive" else None
    if not getattr(args, "image", None):
        from .benchmark import example_image
        args.image = example_image(source)
    if not getattr(args, "image", None):
        args.image = "bugfixer-junit:local" if language == "java" else "bugfixer-pytest:local"
    output_root = Path(args.output).expanduser().resolve() if args.output else (Path.home() / "BugFixerRuns").resolve()
    if output_root == source or output_root.is_relative_to(source):
        raise WorkspaceError("Run output must be outside the original repository")
    run_dir = output_root / (datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6])
    run_dir.mkdir(parents=True, exist_ok=False)
    scenario = None
    if getattr(args, 'fresh_benchmark', False):
        from .benchmark import example_id, ROOT
        scenario = example_id(source)
        if scenario:
            example_source = source
            source = run_dir/'benchmark_workspace'
            shutil.copytree(
                ROOT/'benchmark'/'seeds'/scenario,
                source,
                ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", ".git"),
            )
    trace = TraceRecorder(run_dir, verbose=getattr(args, "live_progress", False))
    report = {
        "language": language,
        "detected_project": detected,
        "limits": {**settings, "repair_attempts": settings["max_attempts"]},
        "execution_profile": profile if language == "custom" else None,
        "workflow_mode": "autonomous",
        "requested_test_id": args.test,
        "bug_report": args.bug,
        "repository": str(source),
        "provider": getattr(args, "provider", "ollama"), "model": args.model,
        "context": args.context,
        "thinking_requested": getattr(args, "thinking", True),
        "test_id": args.test,
        "notes": ["Passing available tests does NOT prove a universal fix.",
                  (
                      'Ollama may provide thinking text; ChatGPT does not expose private reasoning. Returned'
                      ' text is not a verified record of internal computation.'
                  ),
                  "The trace/dashboard may include sensitive repository source and test logs; keep them private."],
        "attempts": [], "decision": "NOT_REVIEWED", "result": "UNRESOLVED",
    }
    if scenario:
        report.update(
            benchmark_scenario=scenario,
            benchmark_example=str(example_source),
            benchmark_fresh_copy=True,
        )
    if getattr(args, "watch_live", False) or getattr(args, "on_run", None):
        import webbrowser
        generate(run_dir, report, live=True)
        trace.on_change = lambda _: generate(run_dir, report, live=True)
        if getattr(args, "on_run", None):
            args.on_run(run_dir)
        else:
            webbrowser.open((run_dir / "agent_inspector.html").as_uri())
    trace.log("System", "run.started", "Investigation started", details={
        "repository": str(source), "bug_report": args.bug, "test": args.test,
        "provider": getattr(args, "provider", "ollama"), "model": args.model, "context": args.context,
        "thinking_requested": getattr(args, "thinking", True),
    })
    temporary_workspace = None
    try:
        temporary_workspace, baseline_copy = prepare_copy(source)
        trace.log("System", "tool.workspace", "Created an isolated working copy", details={
            "original_repository": str(source), "working_copy": str(baseline_copy),
            "original_repository_modified": False,
        }, status="DONE")
        if language == 'custom':
            from .workspace import valid_source
            for name in profile['editable_files']:
                valid_source(baseline_copy, name, language=language, profile=profile)
        deadline = time.monotonic()+settings['max_minutes']*60
        def check_budget():
            if time.monotonic() >= deadline:
                raise WorkspaceError('Investigation time budget reached')
        model = args.model_factory(trace) if getattr(args, "model_factory", None) else LocalModel(args.model, context=args.context, trace=trace,
                           thinking=getattr(args, "thinking", True))
        original_ask = model.ask
        def bounded_ask(*a, **kw):
            check_budget()
            result = original_ask(*a, **kw)
            check_budget()
            return result
        model.ask = bounded_ask
        def bounded_test(workspace, **kw):
            check_budget()
            result = traced_test(trace, workspace, language=language, profile=profile, **kw)
            check_budget()
            return result
        if language == 'adaptive':
            run_adaptive(args, report, run_dir, baseline_copy, trace, model, check_budget)
        else:
            run_autonomous(args, report, run_dir, baseline_copy, trace, model, bounded_test)
            if (
                automatic
                and not args.test
                and not report['attempts']
                and report['result'] in ('BLOCKED', 'UNCONFIRMED')
                and language in ('python', 'java')
            ):
                previous = report.get('baseline_test')
                report['initial_execution'] = previous
                # When existing tests ran successfully, preserve them as regression checks.
                regression = (lambda root: bounded_test(
                    root,
                    image=args.image,
                    description='existing regression suite',
                )) if previous and previous.get('status') == 'PASSED' else None
                run_adaptive(
                    args,
                    report,
                    run_dir,
                    baseline_copy,
                    trace,
                    model,
                    check_budget,
                    regression=regression,
                )
        return report, run_dir
    except (OllamaError, WorkspaceError, OSError, ValueError) as exc:
        report["result"] = "BLOCKED"
        report["error"] = str(exc)
        trace.log("System", "workflow.error", "Investigation stopped due to an error",
                  details={"error": str(exc)}, status="ERROR")
        return report, run_dir
    except Exception as exc:
        # Preserve diagnostics even for unexpected implementation errors. Never dump
        # arbitrary exception text, locals, or credentials from a cloud transport.
        frames = traceback.extract_tb(exc.__traceback__)
        location = next(
            (frame for frame in reversed(frames) if Path(frame.filename).parent.name == 'bugfixer'),
            None,
        )
        error_type = type(exc).__name__
        where = f"{Path(location.filename).name}:{location.lineno} ({location.name})" if location else "unavailable"
        report['result'] = 'BLOCKED_INTERNAL_ERROR'
        report['error'] = f'Internal BugFixer error: {error_type} at {where}. See the saved trace.'
        report['internal_error'] = {'type': error_type, 'location': where}
        report['application_available'] = False
        trace.log(
            'System',
            'workflow.error',
            'Unexpected implementation error',
            details={'error': report['error'], **report['internal_error']},
            status='ERROR',
        )
        return report, run_dir
    finally:
        if temporary_workspace is not None:
            shutil.rmtree(temporary_workspace, ignore_errors=True)
        trace.on_change = None  # Last report must be stable, without auto-refresh.
        trace.log("System", "run.completed", f'Investigation ended: {report["result"]}',
                  details={"result": report["result"], "attempts": len(report["attempts"]),
                           "original_repository_modified": False}, status="DONE")
        write_json(run_dir / "report.json", report)
        try:
            generate(run_dir, report)
        except OSError as exc:
            print(
                f"Final inspector update failed; saved JSON and trace remain available: {exc}",
                flush=True,
            )


def record_review(run_dir, report, choice):
    """Record developer approval and apply the verified snapshot for new runs."""
    if (
        report.get("result") not in ("TESTS_PASSED_REVIEW_REQUIRED", "UNVERIFIED_REVIEW_REQUIRED")
        or not (run_dir / "proposed_fix.patch").is_file()
    ):
        raise ValueError("No proposed patch available for review")
    if choice not in ("a", "r", "", "d"):
        choice = ""
    if report.get("decision") == "APPLIED_TO_ORIGINAL":
        raise ValueError("Patch already applied; cannot change the review decision")
    if (
        choice == "a"
        and report.get("application_available")
        and report.get("result") == "TESTS_PASSED_REVIEW_REQUIRED"
    ):
        report["application"] = apply_verified(run_dir, report)
        report["decision"] = "APPLIED_TO_ORIGINAL"
    else:
        report["decision"] = {"a": "ACCEPTED_FOR_MANUAL_APPLICATION", "r": "REJECTED"}.get(
            choice,
            "DEFERRED",
        )
    from .trace import utc_now, read_trace
    event_path = run_dir / "trace.jsonl"
    events = read_trace(run_dir)
    event = {"sequence": len(events) + 1, "timestamp": utc_now(),
             "elapsed_seconds": None, "agent": "System", "kind": "review.decision",
             "status": "DONE", "title": "Developer recorded review decision",
             "details": {
                 "decision": report["decision"],
                 "original_repository_modified": report["decision"] == "APPLIED_TO_ORIGINAL",
                 "application": report.get("application"),
             }}
    with event_path.open("a", encoding="utf-8") as trace_file:
        trace_file.write(json.dumps(event, ensure_ascii=False) + "\n")
    write_json(run_dir / "report.json", report)
    try:
        generate(run_dir, report)
    except OSError as exc:
        print(f"Inspector update failed; review saved: {exc}", flush=True)

def main():
    parser = argparse.ArgumentParser(description="BugFixer: local AI debugging")
    parser.add_argument(
        "--repo",
        required=True,
        help="Original repository folder (changes only on explicit acceptance)",
    )
    parser.add_argument("--bug", required=True, help="Expected vs actual behavior")
    parser.add_argument(
        "--test",
        type=validate_test_id,
        help="Optional existing failing pytest case; otherwise discover tests automatically",
    )
    parser.add_argument("--model", default="qwen3.5:4b-q4_K_M")
    parser.add_argument("--context", default=8192, type=int)
    parser.add_argument("--no-thinking", action="store_false", dest="thinking", default=True,
                   help="Do not request Ollama's optional model-provided reasoning text")
    parser.add_argument(
        "--language",
        choices=("auto", "python", "java", "custom", "adaptive"),
        default="auto",
    )
    parser.add_argument("--profile", help="Path to developer-approved custom execution profile JSON")
    for key, default in DEFAULTS.items():
        flag = '--'+key.replace('_', '-')
        if isinstance(default, bool):
            parser.add_argument(flag, default=default, action=argparse.BooleanOptionalAction)
        else:
            parser.add_argument(flag, default=default, type=int)
    parser.add_argument("--image", help="Override the language-specific Docker image")
    parser.add_argument("--output", help="Run output directory; must be outside repo")
    parser.add_argument("--open-report", action=argparse.BooleanOptionalAction, default=True,
                   help="Open the finished HTML inspector automatically (default: on)")
    parser.add_argument("--watch-live", action="store_true",
                   help="Open browser at start; refresh run timeline during execution")
    parser.add_argument("--live-progress", action=argparse.BooleanOptionalAction, default=True,
                   help="Print agent/test milestones to the terminal (default: on)")
    parser.add_argument("--auto-bundle", action=argparse.BooleanOptionalAction, default=True,
                   help="Export a review ZIP after the approval decision (default: on)")
    args = parser.parse_args()
    if not 4096 <= args.context <= 32768:
        parser.error("--context must be between 4096 and 32768")
    try:
        if args.profile:
            args.profile = read_profile(args.profile)
        report, run_dir = investigate(args)
    except (OSError, WorkspaceError, ValueError) as exc:
        parser.error(str(exc))
    print("\nBugFixer result:", report["result"])
    print("Evidence and JSON report:", run_dir / "report.json")
    print("Agent timeline:", run_dir / "trace.jsonl")
    print("Open in your browser:", run_dir / "agent_inspector.html")
    if args.open_report and not args.watch_live:
        import webbrowser
        webbrowser.open((run_dir / "agent_inspector.html").as_uri())
    if "proposed_patch" in report:
        print("Proposed patch (NOT applied to original):", report["proposed_patch"])
        print("Review the patch and the HTML inspector before deciding.")
        choice = input("Developer decision [a=accept (apply if verified) / r=reject / Enter=defer]: ").strip().lower()
        try:
            record_review(run_dir, report, choice)
            print("Review decision:", report["decision"])
        except (ValueError, OSError) as exc:
            print("Review failed:", exc)
    if args.auto_bundle:
        bundle = create_bundle(run_dir)
        print("Run bundle:", bundle)
        print("Inspect the ZIP for sensitive paths, source, and secrets before sharing.")
    return 0 if report["result"] == "TESTS_PASSED_REVIEW_REQUIRED" else 1


if __name__ == "__main__":
    sys.exit(main())
