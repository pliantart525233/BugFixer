# Functions for running tests in Docker

"""Run pytest or JUnit in constrained, network-disabled Docker containers."""
# Imports
import re
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

TEST_ID_PATTERN = re.compile(r"^(?:[A-Za-z0-9_.-]+/)*[A-Za-z0-9_.-]+\.py(?:::[A-Za-z0-9_\[\].-]+)*$")


@dataclass
class TestResult:
    status: str
    exit_code: int | None
    output: str
    command: list[str] | None = None
    duration_seconds: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def validate_test_id(test_id: str) -> str:
    if not TEST_ID_PATTERN.fullmatch(test_id) or any(part == ".." for part in test_id.split("::")[0].split("/")):
        raise ValueError("Test must look like tests/test_math.py::test_case")
    return test_id


def run_pytest(workspace: Path, *, image: str, test_id: str | None = None, timeout: int = 90, collect_only: bool = False) -> TestResult:
    if test_id is not None:
        validate_test_id(test_id)
    arguments = ["-q", "-p", "no:cacheprovider"]
    if collect_only:
        arguments.append("--collect-only")
    if test_id:
        arguments.append(test_id)
    return _run_container(workspace, image, arguments, timeout, language="python")


def run_junit(workspace: Path, *, image: str, test_id: str | None = None, timeout: int = 120, collect_only: bool = False) -> TestResult:
    # Java uses the whole test suite
    if test_id is not None:
        raise ValueError("Java adapter supports automatic full-suite JUnit execution only")
    return _run_container(workspace, image, ["discover" if collect_only else "execute"], timeout,
                          language="java", collect_only=collect_only)


def _run_container(workspace, image, arguments, timeout, *, language, collect_only=False, profile=None):
    name = f"bugfixer-{uuid.uuid4().hex[:12]}"
    command = [
        "docker", "run", "--rm", "--name", name,
        "--network", "none",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--read-only", "--tmpfs", "/tmp:rw,nosuid,noexec,size=128m",
        "--memory", "1024m" if language == "java" else "768m", "--cpus", "1", "--pids-limit", "128" if language == "java" else "96",
        "--user", "65534:65534",
        "--env", "PYTHONDONTWRITEBYTECODE=1",
        "--mount", f"type=bind,source={workspace.resolve()},target=/workspace,readonly",
        "--workdir", "/workspace",
        image, *arguments,
    ]
    if image in ('bugfixer-cnn:local', 'bugfixer-scheduler:local'):
        command[command.index("--memory")+1] = '2048m' if image == 'bugfixer-cnn:local' else '1024m'
        command[command.index(image):command.index(image)] = ['--pull', 'never']
    if language == "custom":
        # Fixed shell wrapper copies the read-only source into a disposable writable tmpfs.
        # User argv is passed as positional arguments, never interpolated into shell code.
        command = command[:-(len(arguments)+1)] + [
            "--pull",
            "never",
            "--entrypoint",
            "/bin/sh",
            image,
            "-c",
            'set -eu; mkdir /tmp/project; cp -R /workspace/. /tmp/project/; cd /tmp/project; exec "$@"',
            "bugfixer",
            *arguments,
        ]
        command[command.index("/tmp:rw,nosuid,noexec,size=128m")] = "/tmp:rw,nosuid,size=512m"
        command[command.index("--memory")+1] = str(profile["memory_mb"])+"m"
        command[command.index("--pids-limit")+1] = "128"
    started = time.perf_counter()
    try:
        process = subprocess.run(
            command,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except FileNotFoundError:
        return TestResult(
            "BLOCKED",
            None,
            "Docker executable not found. Install and start Docker Desktop.",
            command,
            round(time.perf_counter()-started, 2),
        )
    except subprocess.TimeoutExpired:
        try:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return TestResult(
            "BLOCKED",
            None,
            f"Test run exceeded {timeout} seconds",
            command,
            round(time.perf_counter()-started, 2),
        )
    raw_output = process.stdout + "\n" + process.stderr
    # Keeping the first and last parts of long test outputs
    output = raw_output if len(raw_output) <= 64000 else raw_output[:32000]+"\n[Output truncated in middle]\n"+raw_output[-32000:]
    if process.returncode == 0:
        status = "PASSED"
        if language == "custom" and not collect_only and profile["success_marker"] not in output:
            status = "BLOCKED"
        if language == "java" and not collect_only:
            # A process exit of 0 alone is insufficient: require executed successful tests.
            if (
                not re.search(r"\[\s*[1-9]\d* tests? successful\s*\]", output)
                or re.search(r"\[\s*[1-9]\d* tests? aborted\s*\]", output)
            ):
                status = "BLOCKED"
    elif language == "java" and process.returncode == 3:
        status = "COMPILE_ERROR"
    elif language == "custom":
        status = "FAILED" if not collect_only and process.returncode in profile["failure_codes"] else "BLOCKED"
    elif process.returncode == 1:
        status = "FAILED"
    else:
        status = "BLOCKED"  # pytest collection errors, missing image, Docker errors, no tests
    return TestResult(status, process.returncode, output, command, round(time.perf_counter()-started, 2))


def run_custom(workspace, *, image, profile, test_id=None, collect_only=False):
    if test_id is not None:
        raise ValueError("Custom profiles use full-suite execution")
    command = profile['discover_command'] if collect_only else profile['test_command']
    if command is None:
        return TestResult(
            'PASSED',
            None,
            'No discovery command configured; full suite only (not a test result).',
        )
    return _run_container(
        workspace,
        image,
        command,
        profile['timeout'],
        language='custom',
        collect_only=collect_only,
        profile=profile,
    )
