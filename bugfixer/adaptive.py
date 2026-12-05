# Functions for creating and running tests when the project has no test framework

"""Framework-free fallback: frozen, model-generated probes or clearly unverified proposals.
No model-controlled host commands, dependency installs, or writable repository mounts.
"""
# Imports
import ast
import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from .profiles import EXTENSIONS, MARKERS, limits
from .workspace import valid_source, WorkspaceError, IGNORE
from .runner import TestResult
from .autonomous import Tools, manager, specialist, apply_edits, cumulative_patch, MAX_PROPOSAL_CORRECTIONS, compact
from .application import save_verified, digest


def auto_profile(root):
    """Conservative automatic allowlist; never include tests, config, or unknown binary files."""
    allowed = []
    for source_path in sorted(root.rglob('*')):
        if (
            not source_path.is_file()
            or source_path.is_symlink()
            or source_path.suffix.lower() not in set(EXTENSIONS)|{'.ipynb'}
        ):
            continue
        name = source_path.relative_to(root).as_posix()
        if any((
            part in IGNORE
            or part.startswith('.')
            or 'secret' in part.lower()
            or part.lower() in ('credentials', 'credentials.py', 'passwords.py')
        ) for part in source_path.relative_to(root).parts):
            continue
        try:
            valid_source(root, name, language='custom', profile={'editable_files': [name]})
        except (ValueError, OSError):
            continue
        allowed.append(name)
    return {'editable_files': allowed, 'adaptive': True}


PY_WRAPPER = '''import os, sys, runpy, traceback
sys.path.insert(0, "/workspace")
sys.path.insert(0, "/probe")
try:
    runpy.run_path("/probe/reproduce.py", run_name="__main__")
except AssertionError:
    traceback.print_exc()
    print("BUGFIXER_PROBE_ASSERTION_FAILED", flush=True)
    sys.exit(10)
except BaseException:
    traceback.print_exc()
    sys.exit(11)
else:
    print("BUGFIXER_PROBE_COMPLETED", flush=True)
'''
# The Java harness is a public class BugFixerProbe with a main method and explicit assertions.
JAVA_WRAPPER = '''set -eu
mkdir /tmp/classes
javac -d /tmp/classes "$@" /probe/BugFixerProbe.java || exit 11
java -ea -Djava.awt.headless=true -cp /tmp/classes BugFixerProbe > /tmp/probe-output 2>&1 && { cat /tmp/probe-output; echo BUGFIXER_PROBE_COMPLETED; exit 0; }
cat /tmp/probe-output
if grep -q 'java.lang.AssertionError' /tmp/probe-output; then echo BUGFIXER_PROBE_ASSERTION_FAILED; exit 10; fi
exit 11
'''


def validate_probe(proposal, files):
    kind = proposal.get('probe_kind')
    code = proposal.get('probe_code')
    if (
        kind not in ('python', 'java')
        or not isinstance(code, str)
        or not 1 <= len(code) <= 12000
        or '\x00' in code
    ):
        raise ValueError('No valid Python or Java reproduction probe proposed')
    source_files = proposal.get('source_files')
    if (
        not isinstance(source_files, list)
        or not source_files
        or len(source_files)>60
        or any(not isinstance(x, str) or x not in files for x in source_files)
    ):
        raise ValueError('Probe must reference existing indexed source files')
    if kind == 'python':
        if not any(x.endswith(('.py', '.ipynb')) for x in source_files):
            raise ValueError('Python probe needs Python source or notebook')
        tree = ast.parse(code)
        if not any(isinstance(n, ast.Assert) for n in ast.walk(tree)):
            raise ValueError('Probe needs an explicit assertion of expected behavior')
    else:
        if (
            any(not x.endswith('.java') for x in source_files)
            or 'class BugFixerProbe' not in code
            or 'assert ' not in code and 'AssertionError' not in code
        ):
            raise ValueError('Java probe needs BugFixerProbe class, Java source paths and assertions')
    return kind, code, list(dict.fromkeys(source_files))


def run_probe(workspace, probe_dir, kind, refs, *, image=None, timeout=90):
    name = 'bugfixer-probe-'+uuid.uuid4().hex[:12]
    image = image or ('bugfixer-pytest:local' if kind == 'python' else 'bugfixer-junit:local')
    command = [
        'docker',
        'run',
        '--rm',
        '--name',
        name,
        '--pull',
        'never',
        '--network',
        'none',
        '--cap-drop',
        'ALL',
        '--security-opt',
        'no-new-privileges',
        '--read-only',
        '--tmpfs',
        '/tmp:rw,nosuid,noexec,size=128m',
        '--memory',
        '1024m',
        '--cpus',
        '1',
        '--pids-limit',
        '128',
        '--user',
        '65534:65534',
        '--env',
        'PYTHONDONTWRITEBYTECODE=1',
        '--mount',
        f'type=bind,source={workspace.resolve()},target=/workspace,readonly',
        '--mount',
        f'type=bind,source={probe_dir.resolve()},target=/probe,readonly',
        '--workdir',
        '/workspace',
    ]
    if kind == 'python':
        command += ['--entrypoint', 'python', image, '-B', '/probe/wrapper.py']
    else:
        command += ['--entrypoint', '/bin/sh', image, '/probe/wrapper.sh', *['/workspace/'+x for x in refs]]
    start = time.monotonic()
    try:
        process = subprocess.run(
            command,
            capture_output=True,
            encoding='utf-8',
            errors='replace',
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(['docker', 'rm', '-f', name], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return TestResult(
            'BLOCKED',
            None,
            'Probe exceeded time limit',
            command,
            round(time.monotonic()-start, 2),
        )
    except OSError as exc:
        return TestResult('BLOCKED', None, str(exc), command, round(time.monotonic()-start, 2))
    output = (process.stdout+'\n'+process.stderr)[-18000:]
    status = 'BLOCKED'
    if process.returncode == 0 and 'BUGFIXER_PROBE_COMPLETED' in output:
        status = 'PASSED'
    elif process.returncode == 10 and 'BUGFIXER_PROBE_ASSERTION_FAILED' in output:
        status = 'FAILED'
    return TestResult(status, process.returncode, output, command, round(time.monotonic()-start, 2))


class AdaptiveTools(Tools):
    adaptive = True
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.files = [name for name in self.files if (Path(name).suffix.lower() in EXTENSIONS or Path(name).name in MARKERS) and not any('secret' in part.lower() or part.lower() in ('credentials', 'credentials.py', 'passwords.py') for part in Path(name).parts)]
    def invoke(self, role, action, args):
        if action == 'detect_environment':
            from .profiles import detect
            return detect(self.workspace)
        if action == 'read_notebook':
            name = args.get('path')
            cell_index = args.get('cell')
            if name not in self.files or not name.endswith('.ipynb'):
                raise ValueError('Select an indexed notebook')
            cells = json.loads(valid_source(
                self.workspace,
                name,
                require_non_test=False,
                language='custom',
            ).read_text(encoding='utf-8'))['cells']
            if cell_index is None:
                return {'cells': [{
                    'index': cell_number,
                    'type': cell.get('cell_type'),
                    'preview': ''.join(cell.get('source', []))[:240],
                } for cell_number, cell in enumerate(cells)][:100]}
            if type(cell_index) is not int or not 0 <= cell_index<len(cells):
                raise ValueError('Invalid notebook cell')
            return {
                'file': name,
                'cell': cell_index,
                'content': ''.join(cells[cell_index].get('source', []))[:4500],
            }
        if action in ('discover_tests', 'run_test'):
            raise ValueError('Adaptive fallback has no established suite; propose a frozen probe instead')
        return super().invoke(role, action, args)


def prepare_reproduction_probe(args, report, run_dir, investigation_tools, model, check_budget):
    """Create a standalone test, reproduce the bug and freeze the test for later use."""
    baseline = investigation_tools.workspace
    trace = investigation_tools.trace
    manager_decision = manager(
        model,
        trace,
        report,
        'ReproductionAgent',
        {'mode': 'adaptive', 'files': investigation_tools.files[:30]},
    )
    reproduction_plan = specialist(model, trace, 'ReproductionAgent', investigation_tools,
        (
            'Inspect source and environment. If feasible, propose a tiny standalone reproduction '
            'probe with explicit assertions of expected behavior, no pytest/JUnit required. Python'
            ' can import modules, run scripts via subprocess or execute only relevant notebook '
            'cells using json and exec. Java uses public class BugFixerProbe with main and '
            'explicit assertions; list all required Java source files. Use synthetic data only. '
            'Include several independent assertions covering representative inputs and relevant '
            'boundary cases where feasible; avoid over-specifying behavior not implied by the '
            'report. Return analysis, probe_kind (python/java or null), probe_code (complete '
            'script or class), source_files (relative paths), expected_behavior. If unavailable, '
            'explain why and return probe_kind null. Do not propose a fix in the probe.'
        ),
        {
            'bug_report': args.bug,
            'detected_project': report.get('detected_project'),
        }, manager_decision['focus'])
    report['reproduction_agent'] = reproduction_plan
    trace.log(
        'ReproductionAgent',
        'agent.finding',
        'Adaptive reproduction plan',
        details=reproduction_plan,
        status='DONE',
    )
    probe = None
    result = None
    probe_dir = run_dir/'reproduction_probe'
    # Correcting the probe if it cannot run
    for generation in range(3):
        try:
            kind, code, source_files = validate_probe(reproduction_plan, investigation_tools.files)
            probe_dir.mkdir(exist_ok=True)
            for old_file in probe_dir.iterdir():
                old_file.unlink()
            (probe_dir/('reproduce.py' if kind == 'python' else 'BugFixerProbe.java')).write_text(
                code,
                encoding='utf-8',
            )
            (probe_dir/('wrapper.py' if kind == 'python' else 'wrapper.sh')).write_text(
                PY_WRAPPER if kind == 'python' else JAVA_WRAPPER,
                encoding='utf-8',
                newline='\n',
            )
            hashes = {probe_file.name: digest(probe_file.read_bytes()) for probe_file in probe_dir.iterdir()}
            report['probe'] = {
                'kind': kind,
                'source_files': source_files,
                'expected_behavior': reproduction_plan.get('expected_behavior'),
                'sha256': hashes,
                'generated': True,
            }
            # Reuse the exact same probe for the baseline and every repair
            def probe(root):
                check_budget()
                if {probe_file.name: digest(probe_file.read_bytes()) for probe_file in probe_dir.iterdir()} != hashes:
                    raise WorkspaceError('Frozen reproduction probe changed')
                trace.log(
                    'System',
                    'tool.test.start',
                    'Executing standalone probe',
                    details={'kind': kind, 'generation': generation+1},
                )
                probe_result = run_probe(
                    root,
                    probe_dir,
                    kind,
                    source_files,
                    image=getattr(args, 'adaptive_image', None),
                )
                trace.log(
                    'System',
                    'tool.test.finish',
                    'Standalone probe: '+probe_result.status,
                    details=probe_result.to_dict(),
                    status=probe_result.status,
                )
                check_budget()
                return probe_result
            result = probe(baseline)
            report['baseline_test'] = result.to_dict()
            if result.status in ('FAILED', 'PASSED'):
                break
            error = result.output[-3500:]
        except (ValueError, SyntaxError) as exc:
            error = str(exc)
            report['probe_error'] = error
            result = None
            if reproduction_plan.get('probe_kind') is None:
                break
        report.setdefault(
            'probe_generation_errors',
            [],
        ).append({'generation': generation+1, 'error': error})
        # Do not ask the model to fix unavailable infrastructure. Only repair a script before reproduction.
        if generation == 2 or (result is not None and result.exit_code is None):
            break
        trace.log(
            'ReproductionAgent',
            'workflow.probe_retry',
            'Correct invalid reproduction probe before freezing it',
            details={'error': error},
        )
        reproduction_plan = specialist(model, trace, 'ReproductionAgent', investigation_tools,
            (
                'Correct the standalone reproduction probe, not the repository. Fix imports, '
                'compilation or runtime errors. Preserve the expected behavior and explicit '
                'assertions. Return analysis, probe_kind, probe_code, source_files, expected_behavior.'
                ' Return probe_kind null if execution is unavailable.'
            ),
            {
                'bug_report': args.bug,
                'previous_probe': reproduction_plan,
                'execution_error': error,
            }, 'Repair the reproduction script using actual source and error evidence.')
        report['reproduction_agent'] = reproduction_plan
        if reproduction_plan.get('probe_kind') is None:
            break
    reproduced = bool(result and result.status == 'FAILED')
    if reproduced:
        # The failing assertion must actually relate to the reported symptom, not merely fail.
        assessment = model.ask(
            (
                'You are ReproductionAgent. Assess whether actual assertion failure reproduces the '
                'bug. Return JSON {"matches_bug":true or false,"analysis":"reason"}. Do not assume an '
                'assertion failure proves the report.'
            ),
            {
                'bug_report': args.bug,
                'expected_behavior': reproduction_plan.get('expected_behavior'),
                'probe_code': code,
                'actual_output': result.output[-4000:],
            },
        )
        report['probe_assessment'] = assessment
        reproduced = assessment.get('matches_bug') is True
    report['reproduction_status'] = 'REPRODUCED_GENERATED_PROBE' if reproduced else 'UNCONFIRMED_STATIC_ANALYSIS'
    report['verification'] = {
        'method': 'generated_probe' if reproduced else 'static_only',
        'strength': 'unverified',
        'note': 'Generated tests are weaker evidence than independent developer tests.',
    }
    return reproduction_plan, probe, result, reproduced


def run_adaptive(args, report, run_dir, baseline, trace, model, check_budget, regression=None):
    settings = limits(args)
    profile = auto_profile(baseline)
    # Setting up the investigation report
    report['language'] = 'custom'
    report['execution_profile'] = profile
    report['workflow_mode'] = 'adaptive'
    report['result'] = 'UNRESOLVED'
    report['verification'] = {
        'method': 'static_only',
        'strength': 'unverified',
    }
    report['adaptive_reason'] = report.get('reproduction_status', 'No built-in execution profile')
    report.pop('baseline_test', None)
    if not profile['editable_files']:
        report['result'] = 'BLOCKED_NO_SOURCE_FILES'
        return
    def make_tools(root):
        return AdaptiveTools(root, trace, None, None, 'custom', profile, settings)
    investigation_tools = make_tools(baseline)
    report['repository_source_files'] = len(investigation_tools.files)
    trace.log(
        'System',
        'workflow.adaptive',
        'Automatic framework-free investigation',
        details={'editable_files': profile['editable_files'], 'reason': report['adaptive_reason']},
    )
    # Reproducing the bug before making any changes to the repository
    reproduction_plan, probe, result, reproduced = prepare_reproduction_probe(
        args, report, run_dir, investigation_tools, model, check_budget
    )

    # Diagnosing the bug and proposing repairs
    feedback = []
    seen = set()
    for number in range(1, settings['max_attempts']+1):
        check_budget()
        if number == 1 or settings['rediagnose']:
            focus = manager(
                model,
                trace,
                report,
                'DiagnosisAgent',
                {
                    'reproduction': reproduction_plan,
                    'actual_output': result.output[-3500:] if result else 'Execution unavailable',
                    'feedback': feedback,
                },
            )
            diagnosis = specialist(
                model,
                trace,
                'DiagnosisAgent',
                investigation_tools,
                (
                    'Investigate source and all available evidence. Distinguish observed failures from '
                    'static hypotheses. Return cause, file, evidence, confidence. Inspect notebook cells '
                    'with read_notebook where applicable.'
                ),
                {
                    'bug_report': args.bug,
                    'actual_output': result.output[-3500:] if result else None,
                    'feedback': feedback,
                },
                focus['focus'],
            )
            report['diagnosis_agent'] = diagnosis
            trace.log(
                'DiagnosisAgent',
                'agent.finding',
                'Adaptive diagnosis',
                details=diagnosis,
                status='DONE',
            )
        if not diagnosis.get('cause'):
            return
        focus = manager(model, trace, report, 'RepairAgent', {'diagnosis': diagnosis, 'feedback': feedback})
        candidate = baseline.parent/f'adaptive-{number}'
        shutil.copytree(baseline, candidate)
        attempt_record = {'number': number, 'proposal_corrections': []}
        report['attempts'].append(attempt_record)
        attempt = run_dir/f'attempt-{number}'
        attempt.mkdir()
        repair_data = {'bug_report': args.bug, 'diagnosis': diagnosis, 'feedback': feedback}
        repair_focus = focus['focus']
        for correction in range(MAX_PROPOSAL_CORRECTIONS+1):
            proposal = specialist(
                model,
                trace,
                'RepairAgent',
                make_tools(candidate),
                (
                    'Propose minimal source edits against original code. Return edits list (file, old, '
                    'new; for .ipynb also integer cell index and exact old/new code within that cell), '
                    'reason. Never change tests, verification probe, or configuration.'
                ),
                repair_data,
                repair_focus,
            )
            attempt_record['repair_agent'] = proposal
            try:
                apply_edits(candidate, proposal, 'custom', profile)
                patch, changed = cumulative_patch(baseline, candidate, 'custom', profile)
                fingerprint = digest(patch.encode())
                if fingerprint in seen:
                    raise WorkspaceError('Duplicate candidate')
                seen.add(fingerprint)
                patch_path = attempt/'candidate.patch'
                patch_path.write_text(patch, encoding='utf-8', newline='\n')
                attempt_record.update(patch_file=str(patch_path), changed_files=changed)
                trace.log(
                    'RepairAgent',
                    'tool.patch',
                    'Adaptive candidate prepared',
                    details={'diff': patch, 'changed_files': changed},
                    status='DONE',
                )
                break
            except (ValueError, OSError) as exc:
                error = {'proposal_number': correction+1, 'error': str(exc)}
                attempt_record['proposal_corrections'].append(error)
                trace.log(
                    'RepairAgent',
                    'tool.patch.error',
                    'Adaptive proposal rejected',
                    details=error,
                    status='ERROR',
                )
                if correction == MAX_PROPOSAL_CORRECTIONS:
                    attempt_record['error'] = str(exc)
                    feedback.append({'error': str(exc)})
                    break
                shutil.rmtree(candidate)
                shutil.copytree(baseline, candidate)
                repair_data['proposal_validation_error'] = str(exc)
                repair_data['rejected_proposal'] = compact(proposal, 1600)
                repair_focus = 'Correct rejected proposal against exact current source, without changing the frozen probe.'
                trace.log(
                    'RepairAgent',
                    'workflow.proposal_retry',
                    'Correct adaptive proposal within same repair attempt',
                    details=error,
                )
        if 'error' in attempt_record:
            continue
        # Testing the proposed repair with the frozen probe
        if reproduced:
            candidate_result = probe(candidate)
            attempt_record['full_test_suite'] = candidate_result.to_dict()
            if candidate_result.status == 'FAILED':
                feedback.append({'output': candidate_result.output[-3500:]})
                continue
            if candidate_result.status == 'PASSED':
                if regression:
                    regression_result = regression(candidate)
                    attempt_record['existing_regression_suite'] = regression_result.to_dict()
                    if regression_result.status == 'FAILED':
                        feedback.append({'output': regression_result.output[-3500:]})
                        continue
                    if regression_result.status != 'PASSED':
                        report['verification']['note'] = 'Generated probe passed but existing regression suite was blocked.'
                        reproduced = False
                if reproduced:
                    final = run_dir/'proposed_fix.patch'
                    shutil.copy2(patch_path, final)
                    report['proposed_patch'] = str(final)
                    report['verification'].update(
                        strength='generated_probe',
                        method='generated_probe',
                        existing_regression_passed=bool(regression),
                    )
                    save_verified(run_dir, report, baseline, candidate, changed)
                    report['result'] = 'TESTS_PASSED_REVIEW_REQUIRED'
                    return
            report['verification']['note'] = 'Candidate could not complete the frozen reproduction probe.' if candidate_result.status == 'BLOCKED' else report['verification']['note']
        final = run_dir/'proposed_fix.patch'
        shutil.copy2(patch_path, final)
        report['proposed_patch'] = str(final)
        report['result'] = 'UNVERIFIED_REVIEW_REQUIRED'
        report['application_available'] = False
        trace.log('System', 'workflow.review', 'Unverified proposal; manual review only', status='INFO')
        return
