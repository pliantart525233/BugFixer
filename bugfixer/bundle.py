# Functions for saving the files from an investigation

"""Create a single, inspectable ZIP for sharing a BugFixer investigation.

Default: report, trace, HTML viewer, and generated patches. A source snapshot is
optional and only includes Python or Java source/test files, never arbitrary repository
files. The bundle is NOT anonymized; read it before sharing.
"""
# Imports
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import zipfile


PATCH_RE = re.compile(r"attempt-\d+/candidate\.patch$")
MAX_SOURCE_FILE = 1_000_000
MAX_SOURCE_TOTAL = 8_000_000
EXCLUDED_PARTS = {
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    "secrets",
    ".secrets",
}


def latest_run(root: Path | None = None) -> Path:
    root = root or (Path.home() / "BugFixerRuns")
    candidates = [path for path in root.iterdir() if path.is_dir() and (path / "report.json").is_file()] if root.is_dir() else []
    if not candidates:
        raise FileNotFoundError(f"No BugFixer runs with report.json in {root}")
    return sorted(candidates, key=lambda path: path.name)[-1]


def included_files(run_dir: Path) -> list[tuple[str, bytes]]:
    """Only known diagnostics, never working-copy files or arbitrary attachments."""
    files: list[tuple[str, bytes]] = []
    for name in (
        "report.json",
        "trace.jsonl",
        "agent_inspector.html",
        "proposed_fix.patch",
        "independent_evaluation.json",
    ):
        path = run_dir / name
        if path.is_file() and not path.is_symlink():
            files.append((name, path.read_bytes()))
    for path in sorted(run_dir.glob("attempt-*/candidate.patch")):
        relative = path.relative_to(run_dir).as_posix()
        if PATCH_RE.fullmatch(relative) and path.is_file() and not path.is_symlink():
            files.append((relative, path.read_bytes()))
    for name in ('reproduce.py', 'BugFixerProbe.java', 'wrapper.py', 'wrapper.sh'):
        path = run_dir/'reproduction_probe'/name
        if path.is_file() and not path.is_symlink():
            files.append(('reproduction_probe/'+name, path.read_bytes()))
    if not any(name == "report.json" for name, _ in files):
        raise FileNotFoundError(f"Missing report.json in {run_dir}")
    return files


def optional_sources(run_dir: Path) -> list[tuple[str, bytes]]:
    report = json.loads((run_dir / "report.json").read_text(encoding="utf-8"))
    repo = Path(report["repository"]).expanduser().resolve(strict=True)
    if not repo.is_dir():
        raise NotADirectoryError(f"Repository no longer exists: {repo}")
    total = 0
    files: list[tuple[str, bytes]] = []
    for file in sorted(path for path in repo.rglob("*") if path.suffix in (".py", ".java")):
        relative_path = file.relative_to(repo)
        if any(part in EXCLUDED_PARTS or part.startswith(".") for part in relative_path.parts):
            continue
        if file.is_symlink() or not file.is_file() or file.stat().st_size > MAX_SOURCE_FILE:
            continue
        data = file.read_bytes()
        if total + len(data) > MAX_SOURCE_TOTAL:
            break
        total += len(data)
        files.append((f"source_snapshot/{relative_path.as_posix()}", data))
    return files


def create_bundle(run_dir: Path, *, include_source: bool = False, dest: Path | None = None) -> Path:
    run_dir = run_dir.expanduser().resolve(strict=True)
    if run_dir.is_file():
        run_dir = run_dir.parent
    dest = dest.expanduser().resolve() if dest else (run_dir / "BugFixer_Run_Bundle.zip")
    files = included_files(run_dir)
    if include_source:
        files.extend(optional_sources(run_dir))
    guide = (
        "BUGFIXER RUN BUNDLE\n\n"
        "Start with agent_inspector.html for an easy overview.\n"
        "Read report.json for the final structured result.\n"
        "Read trace.jsonl for the chronological evidence, model inputs/outputs,\n"
        "optional model-provided thinking, tool actions, token counts and timings.\n"
        "Read proposed_fix.patch and attempt-*/candidate.patch for code changes.\n"
        "Optional source_snapshot contains Python/Java source at the time of EXPORT,\n"
        "not necessarily the source as it existed during execution.\n\n"
        "PRIVACY: This bundle is NOT anonymized. Source, prompts, paths, logs,\n"
        "model reasoning text and potentially secrets can be included.\n"
        "Inspect or sanitize the files BEFORE sharing. Do not distribute\n"
        "code you are not authorized to share.\n"
        "A passing test is not proof that a patch fixes every bug.\n"
    ).encode("utf-8")
    files.append(("HOW_TO_REVIEW.txt", guide))
    manifest = {
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source_included": include_source,
        "files": [{"name": name, "size": len(data), "sha256": sha256(data).hexdigest()}
                  for name, data in files],
    }
    files.append(("manifest.json", json.dumps(manifest, indent=2).encode("utf-8")))
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink():
        raise ValueError("Bundle destination may not be a symlink")
    # Write as a temporary file and replace once complete so a failed export
    # doesn't leave a corrupt ZIP that looks ready to share.
    temporary_path = dest.with_suffix(".zip.partial")
    try:
        with zipfile.ZipFile(
            temporary_path,
            "w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            for name, data in files:
                archive.writestr(name, data)
        temporary_path.replace(dest)
    finally:
        temporary_path.unlink(missing_ok=True)
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="Export a BugFixer run as a reviewable ZIP")
    parser.add_argument("run", nargs="?", help="Run directory or report.json path")
    parser.add_argument("--latest", action="store_true", help="Export most recent run in ~/BugFixerRuns")
    parser.add_argument(
        "--include-source",
        action="store_true",
        help="Also include a snapshot of Python/Java source (inspect before sharing)",
    )
    parser.add_argument("--output", help="Custom ZIP destination")
    args = parser.parse_args()
    if bool(args.run) == bool(args.latest):
        parser.error("Provide either RUN_PATH or --latest")
    run_dir = Path(args.run) if args.run else latest_run()
    try:
        bundle = create_bundle(run_dir, include_source=args.include_source,
                               dest=Path(args.output) if args.output else None)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print("BugFixer run bundle:", bundle)
    print("Review the ZIP's contents for secrets and private code before uploading it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
