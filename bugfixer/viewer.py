# Creating the HTML page that displays the results of an investigation

"""Create a self-contained offline HTML dashboard for a BugFixer run.

Usage: python -m bugfixer.viewer C:\\...\\report.json --open
"""
# Imports
import argparse
from html import escape
from itertools import zip_longest
import json
from pathlib import Path
import webbrowser

from .trace import read_trace
from .workspace import write_text_atomic


CSS = """
/* Basic settings for the report */
:root { color-scheme: light; font-family: Arial, 'Segoe UI', sans-serif; background: #fff; color: #292c2e; }
* { box-sizing: border-box; }
body { margin: 0; }
main { max-width: 1160px; margin: auto; padding: 20px 18px 40px; }
a { color: #315b79; }
header { display: flex; justify-content: space-between; gap: 12px; align-items: center; flex-wrap: wrap; border-bottom: 1px solid #c6c7c4; padding-bottom: 10px; }
.brand { font-weight: bold; color: #454b4f; font-size: 13px; }
.eyebrow { font-size: 12px; color: #565c60; }
h1 { font-size: 23px; margin: 15px 0 5px; }
h2 { font-size: 17px; margin: 24px 0 10px; }
p { line-height: 1.5; }
.muted { color: #565c60; }
.subtle { color: #565c60; font-size: 12px; }

/* General information and agent results */
.grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin: 16px 0; }
.panel, .stat, .agentbox, .event { border: 1px solid #c6c7c4; background: #fff; border-radius: 3px; min-width: 0; }
.stat { padding: 12px; background: #f5f5f4; }
.stat small { display: block; color: #565c60; font-size: 12px; }
.stat strong { display: block; margin-top: 5px; font-size: 20px; overflow-wrap: anywhere; }
.panel { padding: 14px; margin: 12px 0; }
.panel p:last-child { margin-bottom: 0; }
.agentgrid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; }
.agentbox { display: block; text-align: left; color: inherit; cursor: pointer; width: 100%; padding: 12px; font: inherit; min-height: 100px; }
.agentbox h3 { font-size: 14px; margin: 0 0 8px; }
.agentbox p { font-size: 12px; color: #565c60; line-height: 1.5; overflow-wrap: anywhere; }
.agentbox:hover, .agentbox:focus-visible { border-color: #315b79; outline-offset: 2px; }
.agentbox .meters { display: flex; flex-wrap: wrap; gap: 5px; margin-top: 10px; }
.mini { font-size: 11px; background: #f0f1f1; color: #454b4f; border: 1px solid #d5d7d7; border-radius: 2px; padding: 3px 5px; }
.pill { display: inline-flex; padding: 4px 7px; border-radius: 3px; font-size: 11px; font-weight: bold; background: #eee; color: #454b4f; overflow-wrap: anywhere; max-width: 100%; }
.pill.good { color: #185c2d; background: #e0f0e3; }
.pill.bad { color: #902b2b; background: #f8e2e2; }
.pill.warn { color: #713e12; background: #f7eddc; }

/* Displaying the code and the proposed changes */
.mono, pre { font-family: Consolas, 'Cascadia Code', monospace; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; tab-size: 4; background: #f6f6f5; border: 1px solid #d5d7d7; padding: 11px; border-radius: 2px; font-size: 12px; line-height: 1.5; max-height: 520px; overflow: auto; }
.diff { color: #292c2e; }
.columns { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
.key { font-size: 12px; font-weight: bold; color: #454b4f; margin: 12px 0 6px; }
.diffgrid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 10px; }
.diffside { background: #f6f6f5; border: 1px solid #c6c7c4; border-radius: 2px; overflow: auto; }
.diffside b { display: block; background: #e9eae9; padding: 8px; font-size: 12px; }
.diffside pre { border: 0; margin: 0; max-height: 340px; white-space: pre; overflow: auto; }
.diffside.before pre { color: #902b2b; }
.diffside.after pre { color: #185c2d; }
.notice { border-left: 3px solid #315b79; padding: 9px 12px; background: #f0f3f5; font-size: 13px; }

/* Events and the controls for filtering them */
.event { margin: 6px 0; overflow: hidden; }
.event > summary { list-style: none; cursor: pointer; display: flex; gap: 9px; align-items: center; padding: 10px 12px; }
.event > summary::-webkit-details-marker { display: none; }
.event > summary::before { content: '+'; font: bold 15px/1 Arial, sans-serif; color: #565c60; }
.event[open] > summary::before { content: '−'; }
.event[open] { border-color: #315b79; }
.eventmain { flex: 1; min-width: 0; overflow-wrap: anywhere; }
.eventmain b { font-size: 13px; }
.eventmain span { display: block; margin-top: 4px; font-size: 12px; color: #565c60; }
.count { font-size: 11px; color: #565c60; }
.eventbody { padding: 0 12px 12px; border-top: 1px solid #d5d7d7; }
.eventbody details { margin-top: 8px; border: 1px solid #d5d7d7; border-radius: 2px; padding: 8px; }
.eventbody details summary { font-size: 13px; color: #315b79; cursor: pointer; }
.eventbody pre { margin: 8px 0 0; }
.filters { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 12px; }
.filter { border: 1px solid #a9adb0; background: #f2f2f1; color: #292c2e; padding: 6px 9px; border-radius: 3px; cursor: pointer; font-size: 12px; }
.filter.active { background: #315b79; border-color: #294d67; color: white; }
button:focus-visible, summary:focus-visible { outline: 2px solid #315b79; outline-offset: 2px; }
.footer { margin-top: 24px; font-size: 12px; color: #565c60; }
[hidden] { display: none !important; }
@media (max-width: 850px) { .grid, .agentgrid { grid-template-columns: repeat(2, minmax(0, 1fr)); } .columns { grid-template-columns: 1fr; } }
@media (max-width: 550px) { main { padding: 14px 10px 30px; } .stat strong { font-size: 17px; } .agentgrid, .diffgrid { grid-template-columns: 1fr; } .event > summary { flex-wrap: wrap; } }
"""
JS = """
(function(){
  const buttons=document.querySelectorAll('.filter[data-stage]');
  const events=document.querySelectorAll('.event[data-agent]');
  const count=document.getElementById('visible-count');
  buttons.forEach(button=>button.addEventListener('click',()=>{
    buttons.forEach(b=>b.classList.remove('active'));button.classList.add('active');
    const tag=button.dataset.stage;let shown=0;
    events.forEach(event=>{const match=tag==='All'||event.dataset.agent===tag;
      event.hidden=!match;if(match)shown++;});
    count.textContent=shown+' events';
  }));
  document.getElementById('expand').addEventListener('click',()=>{
    events.forEach(e=>{if(!e.hidden)e.open=true});
  });
  document.getElementById('collapse').addEventListener('click',()=>{
    events.forEach(e=>e.open=false);
  });
  document.querySelectorAll('.agentbox[data-stage]').forEach(card=>card.addEventListener('click',()=>{
    document.querySelector('.filter[data-stage="'+card.dataset.stage+'"]').click();
    document.getElementById('timeline').scrollIntoView({behavior:'smooth'});
  }));
})();
"""


def safe(value) -> str:
    return escape(str(value), quote=True)


def prettify(value) -> str:
    if isinstance(value, (list, dict)):
        return json.dumps(value, indent=2, ensure_ascii=False)
    return "" if value is None else str(value)


def status_class(status: str) -> str:
    text = (status or "").upper()
    if any(x in text for x in ("PASSED", "REPRODUCED", "DONE", "ACCEPTED")):
        return "good"
    if any(x in text for x in ("ERROR", "FAILED", "BLOCKED", "REJECTED")):
        return "bad"
    return "warn"


def pill(text: str) -> str:
    return f'<span class="pill {status_class(text)}">{safe(text)}</span>'


def field(label: str, value, *, expandable: bool = True) -> str:
    if value is None or value == "":
        return ""
    content = f'<pre>{safe(prettify(value))}</pre>'
    if expandable:
        return f'<details><summary>{safe(label)}</summary>{content}</details>'
    return f'<div class="key">{safe(label)}</div>{content}'


def fallback_events(report: dict) -> list[dict]:
    """Older runs did not record model I/O; never fabricate that information."""
    events = []
    for agent, title, data in [
        ("ReproductionAgent", "Reproduction findings (legacy report)", report.get("reproduction_agent")),
        ("DiagnosisAgent", "Diagnosis findings (legacy report)", report.get("diagnosis_agent")),
    ]:
        if data:
            events.append({"agent": agent, "kind": "legacy.report", "title": title,
                           "details": {
                               "saved_final_output": data,
                               "note": "No raw prompt or model thinking was saved in this older run.",
                           }})
    if report.get("baseline_test"):
        events.insert(0, {"agent": "System", "kind": "legacy.test", "title": "Baseline test (legacy report)",
                          "details": report["baseline_test"]})
    for attempt in report.get("attempts", []):
        events.append({"agent": "RepairAgent", "kind": "legacy.report", "title": f'Attempt {attempt.get("number", "?")}: proposed repair',
                       "details": attempt})
    return events


def agent_overview(report: dict, role: str) -> str:
    if role == "ManagerAgent":
        decisions = report.get("manager_decisions") or []
        return (
            " · ".join(decision.get("next_agent", "?") + ": " + decision.get("reason", "") for decision in decisions)
            or "No delegation recorded yet."
        )
    if role == "ReproductionAgent":
        data = report.get("reproduction_agent") or {}
        return str(data.get("analysis") or report.get("reproduction_status") or "No findings recorded.")
    if role == "DiagnosisAgent":
        data = report.get("diagnosis_agent") or {}
        return str(data.get("cause") or "Not run or no diagnosis recorded.")
    attempts = report.get("attempts") or []
    if not attempts:
        return "No patch attempt recorded."
    last = attempts[-1]
    return str(last.get("repair_agent", {}).get("reason") or last.get("error") or "Patch attempt recorded.")



def agent_metrics(trace: list[dict], role: str) -> dict:
    """Only use measured model-response events; never infer hidden tokens/time."""
    responses = [event for event in trace if event.get("agent") == role and event.get("kind") == "model.response"]
    elapsed = 0.0
    prompt_tokens = 0
    output_tokens = 0
    has_thinking = False
    for event in responses:
        details = event.get("details") or {}
        timing = details.get("timing") or {}
        elapsed += float(timing.get("wall_seconds") or 0)
        prompt_tokens += int(timing.get("prompt_tokens") or 0)
        output_tokens += int(timing.get("output_tokens") or 0)
        has_thinking |= bool(details.get("model_thinking"))
    return {"calls": len(responses), "seconds": round(elapsed, 1),
            "input_tokens": prompt_tokens, "output_tokens": output_tokens,
            "thinking": has_thinking}


def side_by_side_diff(patch: str) -> str:
    """Read-only side-by-side display of changed lines from standard unified diff."""
    if not patch:
        return ""
    before, after = [], []
    deleted, added = [], []

    def flush():
        for old, new in zip_longest(deleted, added, fillvalue=""):
            before.append(old)
            after.append(new)
        deleted.clear()
        added.clear()

    for line in patch.splitlines():
        if line.startswith(("--- ", "+++ ", "diff ", "index ", "@@")):
            flush()
            if line.startswith("--- "):
                before.append(line[4:])
                after.append("")
            elif line.startswith("+++ "):
                before.append("")
                after.append(line[4:])
            continue
        if line.startswith("-"):
            deleted.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
        elif line.startswith(" "):
            flush()
            before.append(line[1:])
            after.append(line[1:])
        else:
            flush()
    flush()
    if not before and not after:
        return ""
    return (f'<div class="diffgrid"><div class="diffside before"><b>Original</b><pre>{safe(chr(10).join(before))}</pre></div>'
            f'<div class="diffside after"><b>Proposed</b><pre>{safe(chr(10).join(after))}</pre></div></div>')


def render_event(event: dict, number: int) -> str:
    details = event.get("details") or {}
    if not isinstance(details, dict):
        details = {"data": details}
    kind = str(event.get("kind", "event"))
    role = event.get("agent") or "System"
    fields = []
    important = [
        ("Model-provided reasoning text (when available)", "model_thinking"),
        ("Final structured output", "parsed_response"),
        ("Application-level system prompt", "system_prompt"),
        ("Application-level input sent to the model", "user_payload"),
        ("Raw response content", "raw_content"),
        ("Patch / diff", "diff"),
        ("Test output", "output"),
        ("Executed command", "command"),
    ]
    displayed_fields = set()
    for label, key in important:
        if key in details and details[key] is not None:
            fields.append(field(label, details[key], expandable=(key not in ("parsed_response", "diff"))))
            displayed_fields.add(key)
    remainder = {key: value for key, value in details.items() if key not in displayed_fields}
    if kind == "model.response" and not details.get("model_thinking"):
        fields.append('<p class="subtle">No model-provided thinking text was returned in this call. '
                      'This is not evidence that no reasoning occurred.</p>')
    if remainder:
        fields.append(field("Other recorded metadata", remainder))
    label = event.get("status") or "INFO"
    summary = f'{pill(label)} <div class="eventmain"><b>{safe(event.get("title", kind))}</b>'
    summary += f'<span>{safe(role)} · {safe(kind)} · {safe(event.get("timestamp", "not recorded"))}</span></div>'
    summary += f'<small class="count">#{number}</small>'
    return (f'<details class="event" data-agent="{safe(role)}"><summary>{summary}</summary>'
            f'<div class="eventbody">{"".join(fields) if fields else "<p>No further details recorded.</p>"}</div></details>')


def render_dashboard(report: dict, trace: list[dict], *, legacy: bool = False, live: bool = False) -> str:
    if not trace:
        trace = fallback_events(report)
        legacy = True
    result = "RUNNING" if live else (report.get("result") or "UNKNOWN")
    baseline = (report.get("baseline_test") or {}).get("status", "NOT_RUN")
    attempts = report.get("attempts") or []
    final_tests = next((attempt.get("full_test_suite", {}).get("status") for attempt in reversed(attempts)
                        if attempt.get("full_test_suite")), "NOT_RUN")
    model = report.get("model", "unknown")
    roles = [("ReproductionAgent", "1. Reproduction"), ("DiagnosisAgent", "2. Diagnosis"),
             ("RepairAgent", "3. Repair")]
    if (
        report.get("workflow_mode") == "autonomous"
        or any(event.get("agent") == "ManagerAgent" for event in trace)
    ):
        roles.insert(0, ("ManagerAgent", "0. Manager"))
    stats = [("Overall result", result), ("Baseline test", baseline),
             ("Full test suite", final_tests), ("Repair attempts", len(attempts))]
    stat_html = "".join(f'<div class="stat"><small>{safe(k)}</small><strong>{safe(value)}</strong></div>' for k, value in stats)
    agent_cards = []
    for role, title in roles:
        agent_metric = agent_metrics(trace, role)
        badges = [f'{agent_metric["calls"]} call(s)', f'{agent_metric["seconds"]}s model time',
                  f'{agent_metric["input_tokens"]} prompt tokens', f'{agent_metric["output_tokens"]} generated tokens']
        badges.append('thinking recorded' if agent_metric['thinking'] else 'no thinking recorded')
        metrics = ''.join(f'<span class="mini">{safe(x)}</span>' for x in badges)
        agent_cards.append(f'<button class="agentbox" data-stage="{safe(role)}">'
                           f'<h3>{safe(title)}</h3><p>{safe(agent_overview(report, role))}</p>'
                           f'<span class="meters">{metrics}</span></button>')
    agent_html = ''.join(agent_cards)
    tabs = '<button class="filter active" data-stage="All">All events</button>'
    tabs += ''.join(f'<button class="filter" data-stage="{safe(stage)}">{safe(label)}</button>'
                    for stage, label in (("System", "System / Tools"),
                                        ("ManagerAgent", "Manager"),
                                        ("ReproductionAgent", "Reproduction"),
                                        ("DiagnosisAgent", "Diagnosis"),
                                        ("RepairAgent", "Repair")))
    events_html = "\n".join(render_event(event, i) for i, event in enumerate(trace, 1))
    patch = report.get("proposed_patch")
    patch_contents = ""
    if patch:
        patch_path = Path(patch)
        if patch_path.is_file():
            patch_contents = patch_path.read_text(encoding="utf-8", errors="replace")
        else:
            patch_contents = f"Patch path in report: {patch} (file unavailable here)"
    patch_html = (f'<h2>Proposed change</h2><div class="panel">'
                  f'{side_by_side_diff(patch_contents)}'
                  f'{field("Full unified diff", patch_contents)}</div>' if patch else "")
    warning = ('This is a legacy report. The earlier run saved final agent outputs but not raw prompts, '
               'Ollama thinking fields, or per-action timestamps. Those cannot be recovered retroactively.'
               if legacy else
               'This page records observable agent inputs, model outputs, available model-provided thinking text, '
               'and tool results. Model-provided thinking is not a guaranteed faithful description of '
               'every internal computation.')
    meta = {'Repository': report.get('repository'), 'Model': model,
            'Language': report.get('language', 'python'), 'Workflow': report.get('workflow_mode'),
            'Selected test': report.get('test_id') or ('Full suite / automatic' if report.get('workflow_mode') == 'autonomous' else None), 'Review decision': report.get('decision'),
            'Provider': report.get('provider', 'ollama'), 'Local context tokens': report.get('context') if report.get('provider', 'ollama') == 'ollama' else None, 'Events': len(trace)}
    meta_html = "".join(f'<p><span class="eyebrow">{safe(k)}:</span> <span class="mono">{safe(value)}</span></p>'
                        for k, value in meta.items() if value is not None)
    refresh = '<meta http-equiv="refresh" content="3">' if live else ''
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{refresh}
    <title>BugFixer Agent Inspector</title><style>{CSS}</style></head><body><main>
    <header><div class="brand">BugFixer — Agent Inspector</div>{pill(result)}</header>
    <h1>Investigation results</h1><p class="muted">Agent responses, test results and changes made during the investigation.</p>
    <div class="grid">{stat_html}</div>
    <div class="notice"><b>About the recorded evidence:</b> {safe(warning)}</div>
    <h2>Agent results</h2><p class="subtle">Select an agent card to filter the evidence timeline. Times and tokens are measured from saved model replies.</p><div class="agentgrid">{agent_html}</div>
    {patch_html}
    <h2 id="timeline">Execution timeline</h2><p class="subtle">Expand a model request to see the instructions and code it received; expand its response to see returned JSON and any model-provided thinking. Check tool.test.finish for actual outcomes.</p><div class="filters">{tabs}
    <button class="filter" id="expand">Expand shown</button><button class="filter" id="collapse">Collapse all</button></div>
    <p class="subtle" id="visible-count">{len(trace)} events</p>
    {events_html if trace else '<div class="panel">No events were recorded.</div>'}
    <h2>Run metadata</h2><div class="panel">{meta_html}
    <p class="subtle">The original repository stays unchanged until explicit acceptance of a verified patch. Older runs support manual application only. Passing tests does not establish universal correctness.</p></div>
    {f'<p class="notice">LIVE PREVIEW — refreshing every 3 seconds. Timeline entries are appended as work happens. Expand details after the run ends for easier reading.</p>' if live else ''}
    <p class="footer">Stored locally. No remote scripts, fonts, or external network requests. This file may contain source code and test logs; do not publish it without reviewing sensitive data.</p>
    </main><script>{JS}</script></body></html>'''


def generate(run_dir: Path, report: dict | None = None, *, live: bool = False) -> Path:
    if report is None:
        report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    events = read_trace(run_dir)
    file = run_dir / "agent_inspector.html"
    write_text_atomic(file, render_dashboard(report, events, live=live))
    return file


def main() -> int:
    parser = argparse.ArgumentParser(description="Build or open the local BugFixer agent inspector")
    parser.add_argument("report", help="Path to existing report.json or its parent run directory")
    parser.add_argument("--open", action="store_true", help="Open result in your default browser")
    args = parser.parse_args()
    given = Path(args.report).expanduser().resolve()
    run_dir = given.parent if given.is_file() else given
    dashboard = generate(run_dir)
    print("Agent inspector:", dashboard)
    if args.open:
        webbrowser.open(dashboard.as_uri())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
