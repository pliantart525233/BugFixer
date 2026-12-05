# Creating the local web application and its endpoints

"""Local-only FastAPI interface. One investigation at a time; no remote access."""
# Imports
from argparse import ArgumentParser, Namespace
from pathlib import Path
from threading import Lock, Thread
from typing import Literal
import json
import re
import secrets
import subprocess
import uuid
import webbrowser
from urllib.request import urlopen

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .coordinator import investigate, record_review
from .chatgpt import ChatGPTSession, ChatGPTModel, stream_response, SignInError, response_body
from .llm import OllamaError
from .bundle import create_bundle
from .runner import validate_test_id
from .profiles import detect, validate_profile
from .benchmark import benchmark_examples, example_id, evaluate

ASSETS = Path(__file__).parent / 'static'
RUN_ID = re.compile(r'\d{8}-\d{6}-[a-f0-9]{6}')
EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


class Submission(BaseModel):
    repo: str = Field(min_length=1, max_length=2048)
    bug: str = Field(min_length=1, max_length=8000)
    language: Literal['auto', 'python', 'java', 'custom', 'adaptive'] = 'auto'
    test: str | None = Field(default=None, max_length=300)
    model: str = Field(default='qwen3.5:4b-q4_K_M', min_length=1, max_length=150)
    context: int = Field(default=8192, ge=4096, le=32768)
    thinking: bool = True
    provider: Literal["ollama", "chatgpt"] = "ollama"
    cloud_consent: bool = False
    max_attempts: int = Field(default=3, ge=1, le=20)
    diagnosis_actions: int = Field(default=12, ge=1, le=40)
    repair_actions: int = Field(default=8, ge=1, le=40)
    max_minutes: int = Field(default=30, ge=1, le=120)
    retain_partial: bool = True
    rediagnose: bool = True
    failure_coverage: bool = True
    profile: dict | None = None


class CloudTest(BaseModel):
    model: str = Field(min_length=1, max_length=150)


class Detection(BaseModel):
    repo: str = Field(min_length=1, max_length=2048)


class Review(BaseModel):
    decision: Literal['a', 'r', 'd']


def create_app(root: Path | None = None, *, engine=investigate, bundle_writer=create_bundle, chatgpt=None):
    chatgpt = chatgpt or ChatGPTSession()
    root = (root or Path.home() / 'BugFixerRuns').resolve()
    root.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    lock = Lock()
    job = {'state': 'idle', 'job_id': None, 'run_id': None, 'error': None}
    app = FastAPI(title='BugFixer local', docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost'])

    @app.middleware('http')
    async def local_security(request: Request, call_next):
        path = request.url.path
        if path not in ('/', '/assets/app.js', '/assets/style.css', '/auth/callback'):
            if not secrets.compare_digest(request.cookies.get('bugfixer_session', ''), token):
                return Response('Open the local BugFixer home page first.', status_code=403)
        if request.method not in ('GET', 'HEAD'):
            origin = request.headers.get('origin')
            if (
                origin and origin != str(request.base_url).rstrip('/')
                or not secrets.compare_digest(request.headers.get('x-bugfixer-token', ''), token)
            ):
                return Response('Forbidden local request', status_code=403)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        # Inspector is embedded only in our own local UI. It has its own inline styles/scripts.
        response.headers['X-Frame-Options'] = 'SAMEORIGIN' if path.endswith('/inspector') else 'DENY'
        response.headers['Content-Security-Policy'] = ((
            "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
            "frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
        ) if path.endswith('/inspector') else (
            "default-src 'self'; script-src 'self'; style-src 'self'; frame-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        ))
        return response

    @app.get('/', response_class=HTMLResponse)
    def home():
        page = (ASSETS/'index.html').read_text(encoding='utf-8').replace('__CSRF_TOKEN__', token)
        response = HTMLResponse(page)
        response.set_cookie('bugfixer_session', token, httponly=True, samesite='strict', path='/')
        return response

    @app.get('/assets/app.js')
    def js():
        return FileResponse(ASSETS/'app.js', media_type='application/javascript')

    @app.get('/assets/style.css')
    def css():
        return FileResponse(ASSETS/'style.css', media_type='text/css')

    def run_path(run_id: str) -> Path:
        if not RUN_ID.fullmatch(run_id):
            raise HTTPException(404, 'Run not found')
        path = root/run_id
        if path.is_symlink() or not path.is_dir() or path.resolve().parent != root:
            raise HTTPException(404, 'Run not found')
        return path

    def artifact(path: Path, name: str) -> Path:
        file = path/name
        if file.is_symlink() or not file.is_file() or file.resolve().parent != path.resolve():
            raise HTTPException(404, 'Artifact not available')
        return file

    def read_report(path):
        try:
            return json.loads(artifact(path, 'report.json').read_text(encoding='utf-8'))
        except (OSError, ValueError, HTTPException):
            return None

    def summary(path):
        report = read_report(path)
        if not report:
            return None
        return {'id': path.name, 'bug': report.get('bug_report', ''), 'repository': report.get('repository', ''),
                'benchmark_fresh_copy': bool(report.get('benchmark_fresh_copy')), 'language': report.get('language', 'python'), 'provider': report.get('provider', 'ollama'), 'model': report.get('model', ''),
                'result': report.get('result', 'UNKNOWN'), 'decision': report.get('decision', 'NOT_REVIEWED'),
                'patch': (
                    (path/'proposed_fix.patch').is_file()
                    and report.get('result') in (
                        'TESTS_PASSED_REVIEW_REQUIRED',
                        'UNVERIFIED_REVIEW_REQUIRED',
                    )
                ), 'verification': report.get('verification'), 'application_available': bool(report.get('application_available')), 'application': report.get('application'), 'independent_evaluation': json.loads((path/'independent_evaluation.json').read_text(encoding='utf-8')) if (path/'independent_evaluation.json').is_file() else None, 'bundle': (path/'BugFixer_Run_Bundle.zip').is_file()}

    @app.get('/api/config')
    def config():
        return {'runs_root': str(root), 'examples': [
            {
                'name': 'Tax calculation (Python)',
                'repo': str(EXAMPLES/'broken_tax'),
                'bug': 'The tax calculation produces an incorrect total.',
                'language': 'auto',
            },
            {
                'name': 'Checkout (Python, multiple files)',
                'repo': str(EXAMPLES/'broken_checkout'),
                'bug': 'Checkout totals and discounts are incorrect, including purchases of exactly 100 dollars.',
                'language': 'auto',
            },
            {
                'name': 'Shipping threshold (Java)',
                'repo': str(EXAMPLES/'broken_java'),
                'bug': 'Orders at the free-shipping threshold are charged shipping.',
                'language': 'auto',
            },
            {
                'name': 'Framework-free fee calculation (Python)',
                'repo': str(EXAMPLES/'framework_free'),
                'bug': 'The total should add a positive service fee to the amount, but subtracts it.',
                'language': 'auto',
            }]+benchmark_examples()}

    @app.post('/api/detect')
    def detect_project(data:Detection):
        try:
            source = Path(data.repo).expanduser().resolve(strict=True)
            if not source.is_dir() or root == source or root.is_relative_to(source) or source.is_relative_to(root):
                raise ValueError('Choose a project outside run storage')
            return detect(source)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/api/chatgpt/status')
    def chatgpt_status():
        return chatgpt.status()

    @app.post('/api/chatgpt/connect')
    def chatgpt_connect(request: Request):
        with lock:
            if job['state'] == 'running':
                raise HTTPException(409, 'Wait until the investigation finishes')
            try:
                redirect = f'http://127.0.0.1:{request.url.port or 80}/auth/callback'
                return {'url': chatgpt.begin(redirect)}
            except SignInError as exc:
                raise HTTPException(422, str(exc)) from None
            except (OSError, ValueError, OllamaError):
                raise HTTPException(
                    422,
                    'Could not start ChatGPT sign-in. Check permissions on the .bugfixer folder.',
                ) from None

    @app.get('/auth/callback')
    def chatgpt_callback(request: Request):
        try:
            chatgpt.complete(request.query_params)
            return RedirectResponse('/?chatgpt=connected', status_code=303)
        except Exception:
            # Do not expose credentials, authorization codes or provider error bodies.
            return RedirectResponse('/?chatgpt=failed', status_code=303)

    @app.get('/api/chatgpt/models')
    def chatgpt_models():
        try:
            return chatgpt.models()
        except OllamaError as exc:
            raise HTTPException(422, str(exc)) from None
        except (ValueError, KeyError, TypeError):
            raise HTTPException(
                422,
                'Invalid ChatGPT model catalog. Reconnect or refresh models.',
            ) from None

    @app.post('/api/chatgpt/test')
    def test_chatgpt(data:CloudTest):
        with lock:
            if job['state'] == 'running':
                raise HTTPException(409, 'Wait until the investigation finishes')
            if (
                not chatgpt.status()['connected']
                or data.model not in [model_entry['id'] for model_entry in chatgpt.catalog]
            ):
                raise HTTPException(422, 'Connect ChatGPT and select an available model first')
            try:
                answer, _ = stream_response(
                    chatgpt.access(),
                    response_body(data.model, 'Reply with exactly: BugFixer connection works.'),
                )
                if not answer.strip():
                    raise OllamaError('ChatGPT returned an empty response.')
                return {'message': 'ChatGPT inference succeeded using '+data.model+' (no repository data sent).'}
            except OllamaError as exc:
                raise HTTPException(422, str(exc)) from None

    @app.post('/api/chatgpt/disconnect')
    def chatgpt_disconnect():
        with lock:
            if job['state'] == 'running':
                raise HTTPException(409, 'Wait until the investigation finishes')
            return {'revoked': chatgpt.disconnect()}

    @app.get('/api/health')
    def health():
        result = {'ollama': False, 'models': [], 'docker': False, 'images': {}}
        try:
            with urlopen('http://127.0.0.1:11434/api/tags', timeout=3) as response:
                result['models'] = [model_entry['name'] for model_entry in json.load(response).get('models', []) if 'name' in model_entry]
                result['ollama'] = True
        except (OSError, ValueError):
            pass
        try:
            process = subprocess.run(
                ['docker', 'info', '--format', '{{.ServerVersion}}'],
                capture_output=True,
                text=True,
                timeout=6,
            )
            result['docker'] = process.returncode == 0
            if result['docker']:
                for language, image in [
                    ('python', 'bugfixer-pytest:local'),
                    ('java', 'bugfixer-junit:local'),
                    ('cnn', 'bugfixer-cnn:local'),
                    ('scheduler', 'bugfixer-scheduler:local'),
                ]:
                    result['images'][language] = subprocess.run(
                        ['docker', 'image', 'inspect', image],
                        capture_output=True,
                        timeout=5,
                    ).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            pass
        return result

    @app.get('/api/status')
    def status():
        with lock:
            snapshot = dict(job)
        if snapshot['run_id']:
            try:
                snapshot['revision'] = (root/snapshot['run_id']/'agent_inspector.html').stat().st_mtime_ns
            except OSError:
                pass
        return snapshot

    @app.get('/api/runs')
    def history():
        rows = []
        for run_directory in sorted(
            root.iterdir(),
            key=lambda run_directory:run_directory.name,
            reverse=True,
        ):
            if RUN_ID.fullmatch(run_directory.name) and run_directory.is_dir() and not run_directory.is_symlink():
                item = summary(run_directory)
                if item:
                    rows.append(item)
            if len(rows) >= 100:
                break
        return rows

    def worker(args):
        def on_run(path):
            with lock:
                job['run_id'] = path.name
        args.on_run = on_run
        try:
            report, path = engine(args)
            with lock:
                job['run_id'] = path.name
            scenario = example_id(Path(args.repo))
            if scenario:
                try:
                    assessment = evaluate(path, scenario)
                except Exception as exc:
                    assessment = {'scenario': scenario, 'independent_status': 'BLOCKED', 'error': str(exc)}
                (path/'independent_evaluation.json').write_text(
                    json.dumps(assessment, indent=2),
                    encoding='utf-8',
                )
            bundle_writer(path)
            with lock:
                job.update(state='finished', error=report.get('error'))
        except Exception as exc:
            # Surface errors without crashing the server or inventing test results.
            with lock:
                job.update(state='error', error=str(exc))

    @app.post('/api/runs', status_code=202)
    def start(data:Submission):
        if not data.bug.strip():
            raise HTTPException(422, 'Enter a bug description')
        try:
            source = Path(data.repo).expanduser().resolve(strict=True)
            if not source.is_dir():
                raise ValueError('Repository must be a directory')
            if root == source or root.is_relative_to(source) or source.is_relative_to(root):
                raise ValueError('Choose a project outside the run storage directory')
            chosen = detect(source)['suggested_profile'] if data.language == 'auto' else data.language
            profile = validate_profile(data.profile) if chosen == 'custom' and (data.profile is not None or data.language == 'custom') else None
            if data.language == 'auto' and not profile:
                chosen = 'auto'
            if data.test:
                if chosen not in ('python', 'auto'):
                    raise ValueError('Java and custom profiles run the full suite; leave test blank')
                validate_test_id(data.test)
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,149}', data.model):
                raise ValueError('Invalid model identifier')
        except (OSError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        with lock:
            if job['state'] == 'running':
                raise HTTPException(409, 'An investigation is already running')
            if data.provider == 'chatgpt':
                if not data.cloud_consent:
                    raise HTTPException(
                        422,
                        'Explicit permission to send project data to OpenAI is required',
                    )
                if (
                    not chatgpt.status()['connected']
                    or data.model not in [model_entry['id'] for model_entry in chatgpt.catalog]
                ):
                    raise HTTPException(422, 'Connect ChatGPT and select an available model first')
            job.update(state='running', job_id=uuid.uuid4().hex, run_id=None, error=None)
            result = dict(job)
        args = Namespace(repo=str(source), bug=data.bug.strip(), language=chosen, test=data.test or None,
                       model=data.model, context=data.context, thinking=data.thinking if data.provider == "ollama" else False, output=str(root),
                       provider=data.provider, model_factory=(lambda trace:ChatGPTModel(
                           data.model,
                           chatgpt,
                           trace,
                           context=data.context,
                       )) if data.provider == "chatgpt" else None,
                       image=None, watch_live=False, live_progress=True, profile=profile, fresh_benchmark=True,
                       max_attempts=data.max_attempts, diagnosis_actions=data.diagnosis_actions, repair_actions=data.repair_actions,
                       max_minutes=data.max_minutes, retain_partial=data.retain_partial, rediagnose=data.rediagnose, failure_coverage=data.failure_coverage)
        Thread(target=worker, args=(args,), daemon=True, name='bugfixer-investigation').start()
        return result

    @app.get('/api/runs/{run_id}')
    def details(run_id:str):
        path = run_path(run_id)
        item = summary(path)
        if item:
            report = read_report(path)
            if item['patch']:
                item['patch_text'] = artifact(path, 'proposed_fix.patch').read_text(encoding='utf-8')
                item['patch_label'] = 'Unverified proposal — manual review only' if item['result'] == 'UNVERIFIED_REVIEW_REQUIRED' else 'Generated-probe verified patch' if (item.get('verification') or {}).get('method') == 'generated_probe' else 'Verified proposed patch'
            else:
                for attempt in reversed(report.get('attempts', [])):
                    number = attempt.get('number')
                    if type(number) is int and 1 <= number <= 20:
                        patch_path = path/f'attempt-{number}'/'candidate.patch'
                        if (
                            patch_path.is_file()
                            and not patch_path.is_symlink()
                            and patch_path.resolve().is_relative_to(path.resolve())
                        ):
                            item['patch_text'] = patch_path.read_text(encoding='utf-8')
                            item['patch_label'] = f'Attempt {number} — not verified, cannot apply'
                            break
            return item
        with lock:
            if job['run_id'] == run_id and job['state'] == 'running':
                return {
                    'id': run_id,
                    'result': 'RUNNING',
                    'decision': 'NOT_REVIEWED',
                    'patch': False,
                    'bundle': False,
                }
        raise HTTPException(404, 'Run has no saved report')

    @app.get('/api/runs/{run_id}/inspector')
    def inspector(run_id:str):
        # Parent page refreshes when the report revision changes; the sandboxed
        # iframe cannot initiate a cross-origin-style self-refresh with cookies.
        page = artifact(run_path(run_id), 'agent_inspector.html').read_text(encoding='utf-8')
        return HTMLResponse(page.replace('<meta http-equiv="refresh" content="3">', ''))

    @app.get('/api/runs/{run_id}/download/{kind}')
    def download(run_id:str, kind:Literal['bundle', 'patch', 'report', 'trace']):
        name = {
            'bundle': 'BugFixer_Run_Bundle.zip',
            'patch': 'proposed_fix.patch',
            'report': 'report.json',
            'trace': 'trace.jsonl',
        }[kind]
        return FileResponse(
            artifact(run_path(run_id), name),
            filename=name,
            media_type='application/octet-stream',
        )

    @app.post('/api/runs/{run_id}/review')
    def review(run_id:str, data:Review):
        path = run_path(run_id)
        with lock:
            if job['state'] == 'running':
                raise HTTPException(409, 'Investigation still running; review after it finishes')
            report = read_report(path)
            if not report:
                raise HTTPException(404, 'No completed report')
            try:
                artifact(path, 'proposed_fix.patch')
                record_review(path, report, data.decision)
                bundle_writer(path)
            except (ValueError, OSError) as exc:
                raise HTTPException(422, str(exc)) from exc
        return summary(path)

    return app


def main():
    import uvicorn
    parser = ArgumentParser(description='Start the local BugFixer web application')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Port must be 1024–65535')
    url = f'http://127.0.0.1:{args.port}/'
    print(f'BugFixer: {url} (local only). Keep this terminal open.', flush=True)
    app = create_app()
    if not args.no_browser:
        @app.on_event('startup')
        async def open_browser():
            from threading import Timer
            timer = Timer(0.8, lambda:webbrowser.open(url))
            timer.daemon = True
            timer.start()
    uvicorn.run(app, host='127.0.0.1', port=args.port, access_log=False)

if __name__ == '__main__':
    main()
