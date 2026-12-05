# BugFixer

BugFixer is a local multi-agent AI debugging application. It reproduces software bugs, investigates their causes, proposes source-code changes and tests those changes before the developer reviews them. It was developed as a software engineering course project.

The application supports local inference with Ollama and optional cloud inference through Sign in with ChatGPT. Test execution and repository management remain local.

## How it works

1. **Manager Agent:** coordinates the investigation and assigns work to the specialists.
2. **Reproduction Agent:** discovers and runs tests or generates a reproduction probe when possible.
3. **Diagnosis Agent:** examines source code and failure evidence to identify likely root causes. Larger failure inventories can be divided into groups.
4. **Repair Agent:** proposes edits to existing source files. BugFixer validates the edits, tests the candidate in a disposable workspace and retains useful partial repairs for subsequent attempts.

The developer reviews the proposed patch, test results and agent timeline in the browser. Only explicitly approved, verified patches can be automatically applied, after checking the original snapshot and creating a backup. Rejection and deferral leave the source unchanged. Unverified suggestions are manual-only.

## Installation

Requirements:

- Python 3.12 recommended (Python 3.13 was used for implementation regression testing).
- Docker with Linux containers (Docker Desktop on Windows).
- Ollama for local AI, or an eligible ChatGPT account for cloud inference.
- Git, if cloning the repository. Internet access is needed for installing dependencies, building images, and optional cloud inference.

Clone or extract the repository, open a terminal in its root, and run:

```sh
python -m venv .venv
```

Activate the virtual environment in PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

On macOS/Linux, use `source .venv/bin/activate`. Alternatively, use your existing Python environment.

```sh
python -m pip install -r requirements-web.txt
```

Start Docker and build the test environments you need. Build the Java image before the Scheduler image because the latter extends it.

```sh
docker build -t bugfixer-pytest:local -f docker/Dockerfile .
docker build -t bugfixer-junit:local -f docker/Dockerfile.java .
docker build -t bugfixer-cnn:local -f docker/Dockerfile.cnn .
docker build -t bugfixer-scheduler:local -f docker/Dockerfile.scheduler .
```

For local AI, start Ollama and download the model used in the original evaluation:

```sh
ollama pull qwen3.5:4b-q4_K_M
```

If that exact model is not available, choose another installed Ollama model and record the change when comparing experiments. Cloud-only users can skip Ollama setup.

## Using the application

```sh
python -m bugfixer.webapp
```

Open <http://127.0.0.1:8765/> if the browser does not open automatically. Keep the terminal running. Use Ctrl+C to stop the server, `--no-browser` to disable automatic browser opening, or `--port 8766` to select another port.

1. Select an example project or enter the absolute path of an authorized local repository.
2. Describe the incorrect behavior and expected result.
3. Select the AI provider, model and investigation settings. Automatic execution detection is the default.
4. Start the investigation and inspect the agent timeline, source excerpts and test results.
5. Review the proposed changes. Accept, reject or defer the repair. Download the run bundle if you need to retain evidence.

The default configuration uses an 8192-token context setting, three repair attempts, 12 diagnosis actions, eight repair actions and a cooperative 30-minute investigation budget. The diagnosis budget applies to each focused invocation; in-flight operations can extend beyond the time budget. Each numbered repair attempt permits up to two proposal corrections before moving on. These settings are configurable.

### ChatGPT provider (optional)

Choose **ChatGPT plan (cloud)**, select **Continue with ChatGPT**, authorize the application through OpenAI's sign-in page, select an available model and use **Test ChatGPT connection**. Explicitly authorize sending project excerpts before starting an investigation. The connection test does not send repository data.

Cloud use is subject to account eligibility, model availability and plan limits. Access and refresh tokens remain in server memory; persistent registration metadata is stored in `~/.bugfixer/chatgpt-host.json`. Restarting the server requires signing in again. Use Disconnect or the account's connected-app settings to revoke access. The cloud integration is browser-only; CLI investigations use Ollama.

The implementation uses the Sign in with ChatGPT flow documented at [OpenAI developer documentation](https://developers.openai.com/siwc/token-sharing-open-source/sign-in). This project is not affiliated with OpenAI.

## Examples and evaluation

| Project | Environment | Checks |
| --- | --- | ---: |
| Tax calculation | Python / pytest | 2 |
| Checkout | Python / pytest | 5 |
| Shipping | Java / JUnit | 4 |
| Framework-free fees | Python / generated probe | Generated |
| Melanoma CNN | Python / CPU PyTorch | 10 |
| University Course Scheduler | Java / embedded Derby | 10 |

The small examples are intentionally defective and accepted patches can modify their source. Restore them from Git before repeating an experiment (after saving any changes you want to keep). The CNN and Scheduler browser investigations use fresh run-specific copies of their defective seeds, so accepting a benchmark repair does not modify the next trial's starting code.

The two larger projects each have ten visible behavioral checks and ten held-out checks with alternate inputs. The best candidate is selected by visible score (earliest candidate wins ties); held-out evaluation is separate and not fed back to the repair agent. Partial candidates are scored but cannot be automatically applied. Blocked or incomplete suites are not treated as valid zero scores. The held-out checks are not a proof of correctness. See [benchmark provenance](benchmark/PROVENANCE.md) for the origin and scope of the fixtures.

Run the benchmark preflight without AI requests to verify the clean references and defective baselines:

```sh
python -m bugfixer.benchmark --list
python -m bugfixer.benchmark --preflight
```

Run both projects using Ollama:

```sh
python -m bugfixer.benchmark --batch --model qwen3.5:4b-q4_K_M --context 8192
```

Use `--scenario CNN` or `--scenario SCH` for a single project. Cloud benchmark runs use the browser. Record the Git commit, model IDs, budgets and the actual visible/independent results for each trial.

### Recorded results

In one live trial per project before the source cleanup, using `gpt-6.2-astra`, both the CNN and Scheduler improved from 0/10 to 10/10 visible checks and passed all ten independent checks each. These are experimental observations, not guaranteed results or a statistically robust success rate. The 20 behavioral checks exercise interacting faults, rather than 20 independent fault-injection trials. The CNN fixture does not perform full model training or clinical validation; the Scheduler tests exercise the database query layer, not Swing interactions.

## Command line and supported environments

For example:

```sh
python -m bugfixer --repo examples/broken_tax --bug "The tax calculation produces an incorrect total." --watch-live
```

Use `python -m bugfixer --help` for settings. Built-in execution supports Python/pytest and conventional Java/JUnit projects; framework-free Python and Java can use bounded generated reproduction probes. Notebook code-cell inspection/editing is supported, but full notebook kernel execution and GPU training are not guaranteed. Unsupported environments can fall back to static analysis or use an explicitly approved custom Docker profile.

Custom profiles require a trusted prebuilt Linux image, a test command with a reliable exit-code/success-marker contract, and an allowlist of editable production files. The image must support `/bin/sh`, `cp`, and unprivileged execution. Example profile (replace with your actual project tooling):

```json
{
  "image": "my-project-toolchain:local",
  "test_command": ["/opt/run-project-tests"],
  "discover_command": null,
  "editable_files": ["src/main.ext"],
  "success_marker": "ALL TESTS PASSED",
  "failure_codes": [1],
  "timeout": 120,
  "memory_mb": 1024
}
```

Select Custom in the browser or use `--language custom --profile path.json`. The wrapper must execute actual tests and emit the marker only on success. It can report individual failures with `BUGFIXER_FAILED: exact-test-id`. BugFixer does not automatically install project dependencies or guarantee support for every language.

## Repository structure

```text
bugfixer/       Application, agent workflow, providers and web interface
benchmark/      Pristine seeds, clean references, held-out tests and catalog
examples/       Example repositories
docker/        Dockerfiles and test launchers
tests/         Implementation regression tests
```

### Reading the source code

Start with `webapp.py` if you want to understand the browser interface, then follow the investigation into `coordinator.py`. The main debugging paths are:

- `autonomous.py`: `run_autonomous()` manages an investigation using existing tests. `reproduce_failure()` establishes the baseline, `diagnose()` investigates failures, `specialist()` runs the agent tool loop, `build_agent_payload()` prepares the bounded evidence, and `test_candidate()` checks the repair.
- `adaptive.py`: `run_adaptive()` handles projects without established tests. `prepare_reproduction_probe()` creates and freezes the standalone probe.
- `runner.py`, `workspace.py`, and `profiles.py`: execution environments, isolated files and input validation.
- `llm.py` and `chatgpt.py`: local and cloud inference. Authentication checks are separate from the debugging workflow.
- `application.py`: applying approved, verified repairs and keeping backups.
- `benchmark.py` and `coverage.py`: scoring candidates and recording failing tests.
- `static/app.js`, `viewer.py`, `trace.py` and `bundle.py`: interface, inspection, trace logging and exported evidence.

The workflow uses dictionaries for reports and model messages so that these can be saved directly as JSON. The source comments describe the major stages. Benchmark fixtures and held-out tests are separate from the application.

## Development tests

```sh
python -m pip install pytest
python -m unittest discover -s tests -v
```

The implementation suite contains 91 tests, including simulated inference and container responses and a local pytest regression. It does not consume live AI usage. Use benchmark preflight for real Docker test execution. The deliberately defective fixtures are not part of the implementation test suite; do not run pytest over the entire repository and expect all fixtures to pass. An optional manual browser test under `tests/manual/` requires Playwright and Chromium at the configured path.

## Security and limitations

- The web application is intended for a single local user, not a public web server. It listens on loopback and uses local session/request checks.
- Containers run with networking disabled, read-only source mounts, resource limits and reduced privileges. Docker is not a perfect security boundary. Use trusted images and authorized code; even tests can execute arbitrary project code.
- Model-proposed edits are bounded and validated. Passing tests does not prove a universal fix. Model explanations are not proof of causality; test discovery and failure parsing are heuristic.
- Reports and run bundles can contain repository source, paths, prompts, test output and personal information. They are stored under `~/BugFixerRuns` (batch results under `~/BugFixerBenchmarks` by default). Keep them private and review before sharing. Local model output may include model-provided thinking; it is not a verified reasoning transcript. Private ChatGPT reasoning is not available.
- Only use the cloud provider with authorization to share the selected project data. Do not commit account metadata, tokens, credentials, medical datasets or real student records.
