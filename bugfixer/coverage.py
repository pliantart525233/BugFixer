# Functions for checking which failed tests have been investigated

"""Conservative failure inventory and model-reported coverage (not proof of causality)."""
# Imports
import re

def failure_ids(output, language):
    if language == 'python':
        return list(dict.fromkeys(re.findall(r'^FAILED\s+(\S+::\S+?)(?=\s|$)', output, re.M)))
    if language == 'java':
        return list(dict.fromkeys(re.findall(r'^\s+(JUnit Jupiter:[^\n]+)\s*$', output, re.M)))
    # Custom runner may emit one standardized marker for each failed test.
    return list(dict.fromkeys(re.findall(r'^BUGFIXER_FAILED:\s*(\S[^\n]*)$', output, re.M)))

def resolve_id(value, ids):
    if not isinstance(value, str):
        return None
    if value in ids:
        return value
    # Checking if the short name belongs to only one failed test
    aliases = [i for i in ids if i.rsplit('::', 1)[-1] == value or i.rsplit(':', 1)[-1].strip() == value]
    return aliases[0] if len(aliases) == 1 else None


def check_coverage(result, ids, read_paths):
    covered = {}
    weak = []
    for key in ('failure_coverage', 'defects', 'findings'):
        entries = result.get(key, [])
        if isinstance(entries, dict):
            entries = [dict(v, test_id=k) for k, v in entries.items() if isinstance(v, dict)]
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            tests = item.get('test_ids', item.get('tests', item.get('test_id', item.get('test'))))
            if not isinstance(tests, list):
                tests = [tests]
            file = item.get('file', item.get('path'))
            cause = item.get('cause', item.get('root_cause'))
            evidence = item.get('evidence')
            if not isinstance(file, str) or file not in read_paths or not isinstance(cause, str) or not cause.strip():
                continue
            for test in tests:
                test = resolve_id(test, ids)
                if test is None:
                    continue
                if not isinstance(evidence, str) or not evidence.strip():
                    if test not in weak:
                        weak.append(test)
                    continue
                covered[test] = {'file': file, 'cause': cause, 'evidence': evidence}
    missing = [i for i in ids if i not in covered]
    if not ids:
        status = 'UNAVAILABLE'
    elif missing:
        status = 'INCOMPLETE'
    else:
        status = 'MODEL_REPORTED_COMPLETE'
    return {
        'observed_failures': ids,
        'covered': covered,
        'unexplained': missing,
        'weak_explanations': [i for i in weak if i in missing],
        'status': status,
        'note': 'Coverage checks source inspection and reported explanations, not causal correctness.',
    }


def failure_details(output, language):
    """Bound each assertion separately, rather than dropping earlier failures."""
    ids = failure_ids(output, language)
    if language == 'python':
        sections = re.split(r'^_{3,}\s+(.+?)\s+_{3,}\s*$', output, flags=re.M)
        blocks = {sections[i]: sections[i+1] for i in range(1, len(sections)-1, 2)}
        result = []
        for test_id in ids:
            name = test_id.rsplit('::', 1)[-1]
            block = blocks.get(name, '')
            lines = [x.strip() for x in block.splitlines() if x.startswith(('E ', '>'))]
            summary = next(
                (x for x in output.splitlines() if x.startswith('FAILED '+test_id+' ') or x == 'FAILED '+test_id),
                '',
            )
            result.append({'test_id': test_id, 'assertion': ('\n'.join(lines[:6]) or summary)[:500]})
        return result
    if language == 'java':
        result = []
        for test_id in ids:
            name = test_id.rsplit(':', 1)[-1].strip()
            tree_summary = next((x.strip() for x in output.splitlines() if name+' [X]' in x), '')
            block = output.partition(test_id)[2]
            error = next((x.strip() for x in block.splitlines()[:6] if '=>' in x), '')
            result.append({'test_id': test_id, 'assertion': (tree_summary or error)[:500]})
        return result
    return [{'test_id': x, 'assertion': x} for x in ids]


def evidence_summary(output, language, limit=4500):
    details = failure_details(output, language)
    if not details:
        return output[-limit:]
    # Adding all the test IDs before adding their results
    names = '\n'.join(x['test_id'] for x in details)
    if len(names)>limit:
        return names[:limit]+'\n[Additional failure IDs recorded in structured inventory.]'
    tail = output.strip().splitlines()[-1][:250] if output.strip() else ''
    assertion_budget = max(0, (limit-len(names)-len(details)*5-len(tail)-1)//len(details))
    return '\n'.join(x['test_id']+' : '+x['assertion'][:assertion_budget] for x in details)+'\n'+tail
