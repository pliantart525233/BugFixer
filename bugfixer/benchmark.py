# Functions for running and checking the benchmark projects

"""Local benchmark catalog and independent evaluation. No reference data sent to the AI.
Use disposable copies for repeatable trials; never apply to the user's original research.
"""
# Imports
import argparse
import base64
import json
from pathlib import Path
import shutil
import tempfile
from .application import snapshot, digest
from .workspace import valid_source, IGNORE
from .runner import run_pytest, run_junit

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT/'benchmark'/'catalog.json'
IMAGES = {'python': 'bugfixer-cnn:local', 'java': 'bugfixer-scheduler:local'}

def catalog():
    return json.loads(CATALOG.read_text(encoding='utf-8')) if CATALOG.is_file() else []

def benchmark_examples():
    return [{**scenario, 'repo': str(ROOT/scenario['repo'])} for scenario in catalog()]

def example_id(source):
    for scenario in catalog():
        if source.resolve() == (ROOT/scenario['repo']).resolve():
            return scenario['id']
    return None

def example_image(source):
    scenario_id = example_id(source)
    if scenario_id:
        return IMAGES[next(scenario['language'] for scenario in catalog() if scenario['id'] == scenario_id)]
    return None

def score_suite(outcome, language, expected=10):
    """Parse the terminal test summary; unavailable or incomplete runs are not scores."""
    import re
    status = outcome.status if hasattr(outcome, 'status') else outcome.get('status')
    output = outcome.output if hasattr(outcome, 'output') else outcome.get('output', '')
    if status not in ('PASSED', 'FAILED'):
        return None
    if language == 'java':
        def count(label):
            matches = re.findall(r'\[\s*(\d+) tests? '+label+r'\s*\]', output)
            return int(matches[-1]) if matches else 0
        passed, failed = count('successful'), count('failed')
        if count('found') != expected or count('started') != expected:
            return None
    else:
        # pytest summary is the last line containing the duration, not assertion text.
        lines = [line for line in output.splitlines() if re.search(r'\bin \d+(?:\.\d+)?s\b', line) and re.search(
            r'\b\d+ (?:passed|failed)\b',
            line,
        )]
        if not lines:
            return None
        line = lines[-1]
        def count(label):
            match = re.search(r'\b(\d+) '+label+r'\b', line)
            return int(match.group(1)) if match else 0
        passed, failed = count('passed'), count('failed')
    if passed+failed != expected or (status == 'PASSED') != (passed == expected):
        return None
    return {'passed': passed, 'failed': failed, 'total': expected}


def save_scored_candidate(run_dir, report, baseline, candidate, changed, number, outcome):
    """Save the best fully executed visible-test candidate, even if incomplete.
    This manifest is separate from the application manifest; never grants application rights.
    """
    score = score_suite(outcome, report['language'])
    if score is None:
        return
    record = report['attempts'][-1]
    record['benchmark_score'] = score
    old = report.get('benchmark_best_candidate')
    if old and old['score']['passed'] >= score['passed']:
        return
    hashes = snapshot(baseline)
    after = snapshot(candidate)
    if set(hashes) != set(after) or set(changed) != {name for name in hashes if hashes[name] != after[name]}:
        raise ValueError('Unexpected candidate changes')
    edits = {name: base64.b64encode(valid_source(
        candidate,
        name,
        language=report['language'],
    ).read_bytes()).decode('ascii') for name in changed}
    manifest = {'baseline': hashes, 'candidate': edits, 'language': report['language'], 'attempt': number}
    raw = json.dumps(manifest).encode('utf-8')
    (run_dir/'benchmark_candidate.json').write_bytes(raw)
    report['benchmark_best_candidate'] = {'attempt': number, 'score': score, 'sha256': digest(raw)}


def independent_suite(candidate, lang):
    if lang == 'python':
        (candidate/'test_pipeline.py').unlink()
        shutil.copy2(ROOT/'benchmark/independent/cnn/test_independent.py', candidate/'test_independent.py')
    else:
        (candidate/'src/test/java/SchedulerTest.java').unlink()
        shutil.copy2(
            ROOT/'benchmark/independent/scheduler/IndependentSchedulerTest.java',
            candidate/'src/test/java/IndependentSchedulerTest.java',
        )
    return execute_suite(candidate, lang)


def evaluate(run_dir, scenario):
    """Evaluate the best visible candidate, selected without access to held-out results."""
    row = next(scenario_entry for scenario_entry in catalog() if scenario_entry['id'] == scenario)
    run_dir = Path(run_dir)
    report = json.loads((run_dir/'report.json').read_text(encoding='utf-8'))
    language = row['language']
    expected = row['test_count']
    result = {
        'scenario': scenario,
        'provider': report.get('provider'),
        'model': report.get('model'),
        'run_id': run_dir.name,
        'investigation_result': report.get('result'),
        'attempts': len(report.get('attempts', [])),
        'independent_status': 'NOT_EVALUATED',
    }
    baseline = report.get('baseline_full_suite') or report.get('baseline_test') or {}
    result['baseline_score'] = score_suite(baseline, language, expected)
    best = report.get('benchmark_best_candidate')
    manifest = None
    if report.get('result') == 'TESTS_PASSED_REVIEW_REQUIRED':
        raw = (run_dir/'verified_application.json').read_bytes()
        if digest(raw) != report.get('application_manifest_sha256'):
            raise ValueError('Candidate manifest hash mismatch')
        manifest = json.loads(raw)
        if digest((run_dir/'proposed_fix.patch').read_bytes()) != manifest['patch_sha256']:
            raise ValueError('Patch hash mismatch')
        result['candidate_kind'] = 'verified'
        result['candidate_attempt'] = len(report['attempts'])
        result['visible_score'] = score_suite(
            report['attempts'][-1].get('full_test_suite', {}),
            language,
            expected,
        )
    elif best:
        raw = (run_dir/'benchmark_candidate.json').read_bytes()
        if digest(raw) != best['sha256']:
            raise ValueError('Partial candidate manifest hash mismatch')
        manifest = json.loads(raw)
        result['candidate_kind'] = 'partial'
        result['candidate_attempt'] = best['attempt']
        result['visible_score'] = best['score']
    else:
        result['candidate_kind'] = 'none'
        result['visible_score'] = None
        result['independent_status'] = 'NO_SCORED_CANDIDATE'
        return result
    source_path = ROOT/'benchmark'/'seeds'/scenario
    with tempfile.TemporaryDirectory(prefix='bugfixer-independent-') as temporary_dir:
        candidate = Path(temporary_dir)/'workspace'
        shutil.copytree(source_path, candidate, ignore=shutil.ignore_patterns(*IGNORE))
        if snapshot(candidate) != manifest['baseline']:
            raise ValueError('Project does not match pristine seed baseline')
        for name, encoded in manifest['candidate'].items():
            valid_source(
                candidate,
                name,
                language=language,
            ).write_bytes(base64.b64decode(encoded, validate=True))
        outcome = independent_suite(candidate, language)
        result['independent_status'] = outcome.status
        result['independent_test'] = outcome.to_dict()
        result['independent_score'] = score_suite(outcome, language, expected)
    return result

def execute_suite(root, lang):
    runner = run_pytest if lang == 'python' else run_junit
    return runner(root, image=IMAGES[lang], timeout=120)


def preflight(rows):
    """Validate clean references and defective seeds; no AI requests."""
    reference_results = {}
    for language in sorted({scenario['language'] for scenario in rows}):
        name = 'cnn' if language == 'python' else 'scheduler'
        root = ROOT/'benchmark'/'reference'/name
        clean = execute_suite(root, language)
        reference_results[language] = clean.status
        if score_suite(clean, language) != dict(passed=10, failed=0, total=10):
            reference_results[language] = 'INVALID_SCORE'
        with tempfile.TemporaryDirectory(prefix='bugfixer-preflight-') as temporary_dir:
            copy = Path(temporary_dir)/'reference'
            shutil.copytree(root, copy, ignore=shutil.ignore_patterns(*IGNORE))
            independent_result = independent_suite(copy, language)
            print(f'{name} held-out reference: {independent_result.status}', flush=True)
            if score_suite(independent_result, language) != dict(passed=10, failed=0, total=10):
                reference_results[language] = 'INVALID_SCORE'
        print(f'{name} reference: {clean.status} (expected PASSED)', flush=True)
        if clean.status != 'PASSED':
            print(clean.output[-4000:], flush=True)
    ok = all(v == 'PASSED' for v in reference_results.values())
    for scenario in rows:
        if reference_results[scenario['language']] != 'PASSED':
            continue
        tested = execute_suite(ROOT/'benchmark'/'seeds'/scenario['id'], scenario['language'])
        print(f"{scenario['id']}: {tested.status} (expected FAILED)", flush=True)
        score = score_suite(tested, scenario['language'], scenario['test_count'])
        print('Visible baseline score:', score, flush=True)
        if tested.status != 'FAILED' or score is None:
            print(tested.output[-4000:], flush=True)
            ok = False
        with tempfile.TemporaryDirectory(prefix='bugfixer-preflight-') as temporary_dir:
            copy = Path(temporary_dir)/'seed'
            shutil.copytree(
                ROOT/'benchmark'/'seeds'/scenario['id'],
                copy,
                ignore=shutil.ignore_patterns(*IGNORE),
            )
            independent_result = independent_suite(copy, scenario['language'])
            held_score = score_suite(independent_result, scenario['language'], scenario['test_count'])
            print('Held-out baseline score:', held_score, flush=True)
            if independent_result.status != 'FAILED' or held_score is None:
                ok = False
    return ok


def batch(rows, model, context, output):
    """Sequential local Ollama benchmark. Every scenario starts on a disposable seed copy."""
    from argparse import Namespace
    from .coordinator import investigate
    from .bundle import create_bundle
    import csv
    from datetime import datetime
    output = Path(output).expanduser().resolve()/('benchmark-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    output.mkdir(parents=True, exist_ok=False)
    records = []
    for scenario in rows:
        print(f"\n=== {scenario['id']} ===", flush=True)
        try:
            with tempfile.TemporaryDirectory(prefix='bugfixer-benchmark-') as temporary_dir:
                source = Path(temporary_dir)/'workspace'
                shutil.copytree(
                    ROOT/'benchmark'/'seeds'/scenario['id'],
                    source,
                    ignore=shutil.ignore_patterns(*IGNORE),
                )
                report, path = investigate(Namespace(
                    repo=str(source),
                    bug=scenario['bug'],
                    language=scenario['language'],
                    test=None,
                    model=model,
                    context=context,
                    image=IMAGES[scenario['language']],
                    output=str(output),
                    thinking=True,
                    provider='ollama',
                    max_attempts=3,
                    live_progress=True,
                ))
                result = evaluate(path, scenario['id'])
                (path/'independent_evaluation.json').write_text(
                    json.dumps(result, indent=2),
                    encoding='utf-8',
                )
                create_bundle(path)
                from .trace import read_trace
                events = read_trace(path)
                responses = [event for event in events if event['kind'] == 'model.response']
                record = {k: v for k, v in result.items() if k != 'independent_test'}
                for key in ('baseline_score', 'visible_score', 'independent_score'):
                    score = record.pop(key, None) or {}
                    for metric in ('passed', 'failed', 'total'):
                        record[key+'_'+metric] = score.get(metric)
                record.update(
                    difficulty=scenario['difficulty'],
                    language=scenario['language'],
                    reproduction_status=report.get('reproduction_status'),
                    model_requests=len(responses),
                    elapsed_seconds=max((event.get('elapsed_seconds') or 0 for event in events), default=0),
                )
        except Exception as exc:
            record = {
                'scenario': scenario['id'],
                'difficulty': scenario['difficulty'],
                'language': scenario['language'],
                'model': model,
                'independent_status': 'BLOCKED',
                'error': str(exc),
            }
        records.append(record)
        (output/'results.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
        keys = sorted({k for row in records for k in row})
        with (output/'results.csv').open('w', newline='', encoding='utf-8') as output_file:
            writer = csv.DictWriter(output_file, fieldnames=keys)
            writer.writeheader()
            writer.writerows(records)
        print(record, flush=True)
    print('Results:', output, flush=True)


def main():
    parser = argparse.ArgumentParser(description='List, preflight, independently evaluate or batch-run benchmark scenarios')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--preflight', action='store_true')
    parser.add_argument('--batch', action='store_true')
    parser.add_argument('--scenario')
    parser.add_argument('--run', type=Path)
    parser.add_argument('--model', default='qwen3.5:4b-q4_K_M')
    parser.add_argument('--context', type=int, default=8192)
    parser.add_argument('--output', default=str(Path.home()/'BugFixerBenchmarks'))
    args = parser.parse_args()
    rows = [scenario for scenario in catalog() if not args.scenario or scenario['id'] == args.scenario]
    if not rows:
        parser.error('Unknown scenario')
    if args.list:
        for row in rows:
            print(row['id'], row['name'], row['bug'])
        return
    if args.preflight:
        raise SystemExit(0 if preflight(rows) else 1)
    if args.batch:
        if not 4096 <= args.context <= 32768:
            parser.error('Context must be between 4096 and 32768')
        if not preflight(rows):
            raise SystemExit('Preflight failed; no model investigations started')
        batch(rows, args.model, args.context, args.output)
        return
    if not args.scenario or not args.run:
        parser.error('use --list, --preflight, --batch, or --scenario CNN --run PATH')
    result = evaluate(args.run, args.scenario)
    out = args.run/'independent_evaluation.json'
    out.write_text(json.dumps(result, indent=2), encoding='utf-8')
    print(json.dumps(result, indent=2))

if __name__ == '__main__':
    main()
