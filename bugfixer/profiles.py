# Functions for detecting the project and checking its execution settings

"""Explicit developer-approved execution profiles; no model-controlled commands."""
# Imports
import json
import re
from pathlib import Path, PurePosixPath

MARKERS = {
    'pyproject.toml': 'Python',
    'pytest.ini': 'Python',
    'requirements.txt': 'Python',
    'pom.xml': 'Java / Maven',
    'build.gradle': 'Java / Gradle',
    'build.gradle.kts': 'Java / Gradle',
    'package.json': 'JavaScript / TypeScript',
    'tsconfig.json': 'TypeScript',
    'CMakeLists.txt': 'C / C++',
    'Makefile': 'Make',
    'Cargo.toml': 'Rust',
    'go.mod': 'Go',
    'Gemfile': 'Ruby',
    'composer.json': 'PHP',
    'mix.exs': 'Elixir',
    'Package.swift': 'Swift',
}
EXTENSIONS = {
    '.ipynb': 'Python',
    '.py': 'Python',
    '.java': 'Java',
    '.js': 'JavaScript',
    '.jsx': 'JavaScript',
    '.ts': 'TypeScript',
    '.tsx': 'TypeScript',
    '.c': 'C',
    '.h': 'C / C++',
    '.cpp': 'C++',
    '.cc': 'C++',
    '.hpp': 'C++',
    '.rs': 'Rust',
    '.go': 'Go',
    '.cs': 'C#',
    '.rb': 'Ruby',
    '.php': 'PHP',
    '.swift': 'Swift',
    '.kt': 'Kotlin',
    '.scala': 'Scala',
    '.lua': 'Lua',
    '.v': 'Verilog',
    '.sv': 'SystemVerilog',
    '.sh': 'Shell',
    '.r': 'R',
}

def detect(root):
    from .workspace import IGNORE
    if not root.is_dir():
        raise ValueError('Repository must be a directory')
    markers, languages = {}, set()
    for path in root.rglob('*'):
        relative_path = path.relative_to(root)
        if (
            any(x in IGNORE or x.startswith('.') for x in relative_path.parts)
            or not path.is_file()
            or path.is_symlink()
        ):
            continue
        if path.name in MARKERS:
            markers[relative_path.as_posix()] = MARKERS[path.name]
        elif path.suffix.lower() in ('.csproj', '.sln'):
            markers[relative_path.as_posix()] = 'C# / .NET'
        if path.suffix.lower() in EXTENSIONS:
            languages.add(EXTENSIONS[path.suffix.lower()])
    has_java_tests = (
        any(path.is_file() for path in root.glob('src/main/java/**/*.java'))
        and any(path.is_file() for path in root.glob('src/test/java/**/*.java'))
    )
    has_python_tests = 'Python' in languages and any(path.is_file() for path in root.rglob('test_*.py'))
    # Choosing an existing test runner only when the project fits its layout
    suggestion = 'custom'
    if has_python_tests and languages == {'Python'}:
        suggestion = 'python'
    elif has_java_tests and languages == {'Java'}:
        if not any('Maven' in marker or 'Gradle' in marker for marker in markers.values()):
            suggestion = 'java'
    hints = {
        'JavaScript / TypeScript': 'npm test (dependencies preinstalled)',
        'Java / Maven': 'mvn -o test',
        'Java / Gradle': 'gradle --offline test',
        'Rust': 'cargo test --offline',
        'Go': 'go test ./...',
        'C / C++': 'project-specific build and ctest',
        'C# / .NET': 'dotnet test --no-restore',
        'Ruby': 'bundle exec rspec',
        'PHP': 'vendor/bin/phpunit',
    }
    return {
        'languages': sorted(languages),
        'build_markers': markers,
        'suggested_profile': suggestion,
        'test_command_hints': {k: hints[k] for k in sorted(set(markers.values())) if k in hints},
        'automatic_strategy': 'existing_tests' if suggestion in ('python', 'java') else 'generated_probe_or_static',
        'note': (
            'Detection is heuristic. Automatic mode does not require a custom profile; unsupported'
            ' execution environments fall back to static analysis. Explicit custom commands '
            'require developer approval and a prepared local image.'
        ),
    }

def argv(value, name, optional=False):
    if value is None and optional:
        return None
    if (
        not isinstance(value, list)
        or not 1 <= len(value) <= 64
        or any(not isinstance(x, str) or not x or len(x)>2000 or '\x00' in x for x in value)
    ):
        raise ValueError(f'{name} must be an array of 1–64 nonempty argument strings')
    return value

def validate_profile(value):
    if not isinstance(value, dict):
        raise ValueError('Custom profile must be a JSON object')
    allowed = {
        'image',
        'test_command',
        'discover_command',
        'editable_files',
        'success_marker',
        'failure_codes',
        'timeout',
        'memory_mb',
    }
    if set(value)-allowed:
        raise ValueError('Unknown profile fields: '+', '.join(sorted(set(value)-allowed)))
    image = value.get('image')
    if not isinstance(image, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,199}', image):
        raise ValueError('Supply an existing trusted local Docker image tag or digest')
    files = value.get('editable_files')
    if not isinstance(files, list) or not 1 <= len(files) <= 200:
        raise ValueError('Explicitly list 1–200 editable production files')
    for name in files:
        if (
            not isinstance(name, str)
            or not name
            or '\\' in name
            or ':' in name
            or '\x00' in name
            or PurePosixPath(name).is_absolute()
            or any(x in ('', '.', '..') or x.startswith('.') for x in name.split('/'))
        ):
            raise ValueError('Editable paths must be relative, normalized production files')
    marker = value.get('success_marker')
    if not isinstance(marker, str) or not marker.strip() or len(marker)>200:
        raise ValueError('Supply a literal success_marker emitted only when tests actually pass')
    codes = value.get('failure_codes', [1])
    timeout = value.get('timeout', 120)
    memory = value.get('memory_mb', 1024)
    if not isinstance(codes, list) or not codes or any(type(x) is not int or not 1 <= x <= 124 for x in codes):
        raise ValueError('failure_codes must contain nonzero exit codes 1–124')
    if (
        type(timeout) is not int
        or not 5 <= timeout <= 600
        or type(memory) is not int
        or not 256 <= memory <= 4096
    ):
        raise ValueError('Timeout 5–600 seconds; memory 256–4096 MB')
    return {
        'image': image,
        'test_command': argv(value.get('test_command'), 'test_command'),
        'discover_command': argv(value.get('discover_command'), 'discover_command', True),
        'editable_files': sorted(set(files)),
        'success_marker': marker,
        'failure_codes': codes,
        'timeout': timeout,
        'memory_mb': memory,
    }

def read_profile(path):
    return validate_profile(json.loads(Path(path).read_text(encoding='utf-8')))

DEFAULTS = {
    'max_attempts': 3,
    'diagnosis_actions': 12,
    'repair_actions': 8,
    'max_minutes': 30,
    'retain_partial': True,
    'rediagnose': True,
    'failure_coverage': True,
}

def limits(args):
    settings = {key: getattr(args, key, default) for key, default in DEFAULTS.items()}
    for key, minimum, maximum in [
        ('max_attempts', 1, 20),
        ('diagnosis_actions', 1, 40),
        ('repair_actions', 1, 40),
        ('max_minutes', 1, 120),
    ]:
        if type(settings[key]) is not int or not minimum <= settings[key] <= maximum:
            raise ValueError(f'{key} must be between {minimum} and {maximum}')
    for key in ('retain_partial', 'rediagnose', 'failure_coverage'):
        if type(settings[key]) is not bool:
            raise ValueError(f'{key} must be boolean')
    return settings
