# Functions for creating and checking the working copy of a project

"""Read-only original repo, guarded temporary working copy and patch export."""
# Imports
from pathlib import Path
import shutil
import tempfile
import time

IGNORE = {
    ".git",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    "node_modules",
    ".idea",
    ".vscode",
    "target",
    "build",
    ".gradle",
}
MAX_FILES = 200
MAX_SOURCE_BYTES = 4 * 1024 * 1024


class WorkspaceError(ValueError):
    pass


def prepare_copy(repository: Path) -> tuple[Path, Path]:
    repository = repository.resolve(strict=True)
    if not repository.is_dir():
        raise WorkspaceError("Repository path must be a directory")
    count, size = 0, 0
    # Prevent symlinks or oversized input from escaping the selected repository or exhausting the machine.
    for entry in repository.rglob("*"):
        if any(path in IGNORE for path in entry.relative_to(repository).parts):
            continue
        if entry.is_symlink() or getattr(entry, "is_junction", lambda: False)():
            raise WorkspaceError(f"Symlink not allowed: {entry}")
        if entry.is_file():
            count += 1
            size += entry.stat().st_size
    if count > MAX_FILES or size > MAX_SOURCE_BYTES:
        raise WorkspaceError("BugFixer supports at most 200 files / 4 MB of source")
    temp_dir = Path(tempfile.mkdtemp(prefix="bugfixer-"))
    working = temp_dir / "workspace"
    shutil.copytree(repository, working, ignore=shutil.ignore_patterns(*IGNORE))
    return temp_dir, working


def valid_source(workspace: Path, relative_path: str, *, require_non_test: bool = True, language: str = "python", profile=None) -> Path:
    if not isinstance(relative_path, str) or not relative_path or "\\" in relative_path:
        raise WorkspaceError("Invalid relative path")
    relative_file = Path(relative_path)
    if relative_file.is_absolute() or any(part in (".", "..") for part in relative_file.parts):
        raise WorkspaceError("Absolute paths and parent paths are forbidden")
    if (
        any(part in IGNORE or part.startswith(".") for part in relative_file.parts)
        or language != "custom" and relative_file.suffix != {"python": ".py", "java": ".java"}[language]
    ):
        raise WorkspaceError("Only allowed language source files can be accessed")
    if language == "custom" and require_non_test:
        if relative_path not in (profile or {}).get("editable_files", []):
            raise WorkspaceError("File is not developer-approved for editing")
        from .profiles import MARKERS
        if (
            relative_file.name in MARKERS
            or relative_file.name.lower().endswith((
                ".lock",
                ".json",
                ".toml",
                ".yaml",
                ".yml",
                ".xml",
                ".csproj",
                ".sln",
            ))
            or relative_file.name.lower().startswith(("dockerfile", "test", "spec"))
            or any(x.casefold() in ("spec", "specs", "__tests__", "fixtures") for x in relative_file.parts)
            or relative_file.stem.casefold().endswith(("test", "tests", "spec", "_test", ".test", ".spec"))
        ):
            raise WorkspaceError("Test/build configuration files cannot be edited")
    if language == "java":
        # Only conventional source trees; no build scripts, test fixtures, or configuration edits.
        parts = relative_file.parts
        if len(parts) < 4 or parts[:3] not in (("src", "main", "java"), ("src", "test", "java")):
            raise WorkspaceError("Java source must be in src/main/java or src/test/java")
        if require_non_test and (parts[:3] != ("src", "main", "java") or relative_file.stem.casefold().endswith(("test", "tests", "testcase"))):
            raise WorkspaceError("The model cannot modify Java test files")
    if require_non_test and (relative_file.name.casefold().startswith("test_") or relative_file.name.casefold().endswith("_test.py") or relative_file.name.casefold() == "conftest.py" or any(part.casefold() in ("test", "tests") for part in relative_file.parts)):
        raise WorkspaceError("The model cannot modify test files")
    candidate = workspace / relative_file
    if (
        candidate.is_symlink()
        or not candidate.is_file()
        or not candidate.resolve().is_relative_to(workspace.resolve())
    ):
        raise WorkspaceError("Path not in the working copy")
    if language == "custom":
        try:
            text = candidate.read_text(encoding="utf-8")
        except UnicodeError as exc:
            raise WorkspaceError("Only UTF-8 text files are supported") from exc
        if "\x00" in text:
            raise WorkspaceError("Binary file is not supported")
    return candidate



def write_text_atomic(path: Path, text: str):
    # Replace the file at once. On Windows a browser may briefly lock it.
    temporary = path.with_suffix(path.suffix + ".partial")
    temporary.write_text(text, encoding="utf-8")
    try:
        for attempt in range(8):
            try:
                temporary.replace(path)
                return
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)
