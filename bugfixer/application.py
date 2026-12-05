# Functions for applying a tested repair after the user accepts it

"""Apply only the exact tested candidate after explicit developer approval."""
# Imports
import base64
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from .workspace import IGNORE, MAX_FILES, MAX_SOURCE_BYTES, WorkspaceError, valid_source


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot(root):
    result = {}
    size = 0
    for file_path in root.rglob('*'):
        relative_path = file_path.relative_to(root)
        if any(part in IGNORE for part in relative_path.parts):
            continue
        if file_path.is_symlink() or getattr(file_path, 'is_junction', lambda: False)():
            raise WorkspaceError(f'Unsafe link: {relative_path}')
        if file_path.is_file():
            size += file_path.stat().st_size
            if len(result) >= MAX_FILES or size > MAX_SOURCE_BYTES:
                raise WorkspaceError('Repository exceeds snapshot limits')
            result[relative_path.as_posix()] = digest(file_path.read_bytes())
    return result


def save_verified(run_dir, report, baseline, candidate, changed):
    hashes = snapshot(baseline)
    after = snapshot(candidate)
    if set(hashes) != set(after) or set(changed) != {name for name in hashes if hashes[name] != after[name]}:
        raise WorkspaceError('Unexpected changes in verified candidate')
    edits = {}
    for name in changed:
        file_path = valid_source(
            candidate,
            name,
            language=report['language'],
            profile=report.get('execution_profile'),
        )
        edits[name] = base64.b64encode(file_path.read_bytes()).decode('ascii')
    manifest = {'repository': report['repository'], 'language': report['language'], 'baseline': hashes,
                'profile': report.get('execution_profile'), 'candidate': edits, 'patch_sha256': digest((run_dir/'proposed_fix.patch').read_bytes())}
    encoded = json.dumps(manifest).encode('utf-8')
    (run_dir/'verified_application.json').write_bytes(encoded)
    report['application_manifest_sha256'] = digest(encoded)
    report['application_available'] = True


def apply_verified(run_dir, report):
    manifest_path = run_dir/'verified_application.json'
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise WorkspaceError('No verified snapshot; rerun this investigation before applying automatically')
    encoded = manifest_path.read_bytes()
    if digest(encoded) != report.get('application_manifest_sha256'):
        raise WorkspaceError('Verified snapshot changed after testing')
    edit_manifest = json.loads(encoded)
    if (
        edit_manifest['repository'] != report['repository']
        or edit_manifest['language'] != report['language']
        or edit_manifest.get('profile') != report.get('execution_profile')
    ):
        raise WorkspaceError('Verified snapshot does not match report')
    if digest((run_dir/'proposed_fix.patch').read_bytes()) != edit_manifest['patch_sha256']:
        raise WorkspaceError('Patch changed after verification')
    source = Path(report['repository'])
    if source.resolve(strict=True) != source or not source.is_dir():
        raise WorkspaceError('Repository moved or redirected; rerun investigation')
    if snapshot(source) != edit_manifest['baseline']:
        raise WorkspaceError('Repository changed since investigation; no files changed. Rerun first.')
    targets = {}
    for name, encoded in edit_manifest['candidate'].items():
        file_path = valid_source(
            source,
            name,
            language=report['language'],
            profile=report.get('execution_profile'),
        )
        data = base64.b64decode(encoded, validate=True)
        if name not in edit_manifest['baseline'] or len(data) > MAX_SOURCE_BYTES:
            raise WorkspaceError('Invalid verified file')
        targets[name] = (file_path, data)
    if not targets:
        raise WorkspaceError('No verified changes')
    backup = run_dir/'original_backup'
    backup.mkdir(exist_ok=False)
    staged = {}
    replaced = []
    try:
        for name, (file_path, data) in targets.items():
            backup_file = backup/name
            backup_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file_path, backup_file)
            fd, temporary_path = tempfile.mkstemp(prefix='.bugfixer-', dir=file_path.parent)
            staged[name] = Path(temporary_path)
            with os.fdopen(fd, 'wb') as file_handle:
                file_handle.write(data)
            shutil.copymode(file_path, temporary_path)
        for name, (file_path, _) in targets.items():
            if digest(file_path.read_bytes()) != edit_manifest['baseline'][name]:
                raise WorkspaceError('File changed during approval')
            staged[name].replace(file_path)
            replaced.append(name)
    except Exception as exc:
        failures = []
        for name in reversed(replaced):
            try:
                shutil.copy2(backup/name, targets[name][0])
            except OSError:
                failures.append(name)
        if failures:
            raise WorkspaceError(f'Application failed; rollback incomplete for {failures}. Recover from {backup}') from exc
        shutil.rmtree(backup, ignore_errors=True)
        raise
    finally:
        for temporary_path in staged.values():
            temporary_path.unlink(missing_ok=True)
    return {'files': list(targets), 'backup': str(backup)}
