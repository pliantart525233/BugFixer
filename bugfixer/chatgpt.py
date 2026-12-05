# Functions for connecting to ChatGPT and sending requests to the model

"""Official Sign in with ChatGPT (local OAuth public client). Tokens stay in RAM."""
# Imports
import base64
import hashlib
import gzip
import io
import ssl
import socket
import http.client
import json
import secrets
import re
import time
import uuid
from pathlib import Path
from threading import RLock
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from .llm import OllamaError

AUTH = 'https://auth.openai.com'
API = 'https://api.openai.com/v1'
SCOPES = 'openid profile email offline_access resource.invoke chatgpt.tokens.use.direct'
REQUIRED = {'resource.invoke', 'chatgpt.tokens.use.direct'}

class OpenAITransportError(OllamaError):
    """A safe, classified error. Never contains provider bodies or credentials."""


def _tls_context():
    # Keep OS trust and certificate/hostname verification; add the maintained
    # public CA bundle used by httpx. Never turn verification off.
    context = ssl.create_default_context()
    import certifi
    context.load_verify_locations(cafile=certifi.where())
    return context


def _network_reason(exc):
    reason = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(reason, ssl.SSLCertVerificationError):
        return 'TLS certificate verification failed. Check Windows time and trusted certificates.'
    if isinstance(reason, ssl.SSLError):
        return 'TLS handshake failed. Check network or proxy configuration.'
    if isinstance(reason, socket.gaierror):
        return 'DNS lookup failed. Check network connectivity.'
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return 'HTTPS request timed out. Try another network and a fresh sign-in.'
    if isinstance(
        reason,
        (http.client.IncompleteRead, http.client.RemoteDisconnected, ConnectionResetError, BrokenPipeError),
    ):
        return 'HTTPS connection closed before the response completed. Check the network or proxy.'
    if isinstance(reason, ConnectionRefusedError):
        return 'HTTPS connection was refused. Check network or proxy settings.'
    return 'HTTPS transport error. Check proxy, firewall and internet connectivity.'


def _http_reason(exc):
    # OAuth error identifiers are safe only if explicitly allowlisted.
    known = {'invalid_grant', 'invalid_client', 'unauthorized_client',
             'invalid_request', 'invalid_scope', 'unsupported_grant_type',
             'access_denied', 'temporarily_unavailable', 'server_error'}
    detail = ''
    try:
        value = json.loads(exc.read(65536))
        code = value.get('error') if isinstance(value, dict) else None
        if isinstance(code, str) and code in known:
            detail = ' OAuth error: ' + code + '.'
    except (OSError, ValueError, http.client.HTTPException, TypeError):
        pass
    return f'HTTP {exc.code}.' + detail


def _json(url, *, form=None, token=None):
    headers = {'Accept': 'application/json', 'Accept-Encoding': 'identity', 'User-Agent': 'BugFixer'}
    if token:
        headers['Authorization'] = 'Bearer '+token
    if form is not None:
        headers['Content-Type'] = 'application/x-www-form-urlencoded'
    try:
        with urlopen(
            Request(url, data=urlencode(form).encode() if form is not None else None, headers=headers),
            timeout=60,
            context=_tls_context(),
        ) as response:
            response_bytes = response.read(4*1024*1024+1)
            if len(response_bytes)>4*1024*1024:
                raise OpenAITransportError('JSON response exceeded the permitted size.')
            if response.headers.get('Content-Encoding', '').lower() == 'gzip':
                with gzip.GzipFile(fileobj=io.BytesIO(response_bytes)) as compressed:
                    response_bytes = compressed.read(4*1024*1024+1)
                if len(response_bytes)>4*1024*1024:
                    raise OpenAITransportError('JSON response exceeded the permitted size.')
            try:
                return json.loads(response_bytes)
            except (ValueError, UnicodeError):
                kind = 'HTML' if response_bytes.lstrip().startswith(b'<') else 'non-JSON'
                raise OpenAITransportError(f'OpenAI returned {kind} instead of JSON. A proxy or network login page may be intercepting the response.') from None
    except HTTPError as exc:
        raise OpenAITransportError(_http_reason(exc)) from None
    except (URLError, OSError, http.client.HTTPException) as exc:
        raise OpenAITransportError(_network_reason(exc)) from None
    except (ValueError, EOFError):
        raise OpenAITransportError('Malformed or incomplete HTTPS response.') from None


def verify_identity(id_token, client_id, nonce):
    import jwt
    config = _json(AUTH+'/.well-known/openid-configuration')
    # Never use an arbitrary JWT-supplied URL for keys.
    jwks = config['jwks_uri']
    if not jwks.startswith(AUTH+'/') or config['issuer'] != AUTH:
        raise ValueError('Unexpected OpenAI issuer metadata')
    keys = jwt.PyJWKClient(jwks, timeout=30, ssl_context=_tls_context())
    key = keys.get_signing_key_from_jwt(id_token)
    claims = jwt.decode(
        id_token,
        key.key,
        algorithms=['RS256', 'ES256'],
        audience=client_id,
        issuer=AUTH,
        leeway=5,
        options={'require': ['exp', 'sub', 'nonce', 'iat']},
    )
    if not isinstance(claims['nonce'], str) or not secrets.compare_digest(claims['nonce'], nonce):
        raise ValueError('Invalid nonce')
    if not isinstance(claims['sub'], str) or not claims['sub'].strip():
        raise ValueError('Invalid subject')
    return claims

class SignInError(ValueError):
    """Only fixed, credential-free diagnostic messages may reach the UI."""


def check_auth_dependencies():
    try:
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        if not callable(getattr(jwt, 'PyJWKClient', None)) or not callable(getattr(jwt, 'decode', None)):
            raise ImportError('PyJWT is unavailable')
    except (ImportError, AttributeError):
        raise SignInError('Authentication dependency missing. Run: python -m pip install -r requirements-web.txt') from None


class ChatGPTSession:
    def __init__(self, host_path=None):
        self.host_path = host_path or Path.home()/'.bugfixer'/'chatgpt-host.json'
        self.lock = RLock()
        self.pending = None
        self.session = None
        self.catalog = []
        self.signin_error = None
        self.signin_stage = 'idle'
    def _host(self):
        if self.host_path.exists():
            obj = json.loads(self.host_path.read_text())
            uuid.UUID(obj['host'].removeprefix('urn:uuid:'))
            return obj
        self.host_path.parent.mkdir(parents=True, exist_ok=True)
        obj = {'host': 'urn:uuid:'+str(uuid.uuid4())}
        with self.host_path.open('x', encoding='utf-8') as f:
            json.dump(obj, f)
        return obj
    def begin(self, redirect):
        with self.lock:
            self.signin_error = None
            self.signin_stage = 'preflight'
            check_auth_dependencies()
            if self.session:
                raise SignInError('Disconnect the current account first.')
            host = self._host()
            state = secrets.token_urlsafe(32)
            nonce = secrets.token_urlsafe(32)
            verifier = secrets.token_urlsafe(64)
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            client_id = host.get('client_id', 'dynamic_agent_client')
            self.pending = dict(
                state=state,
                nonce=nonce,
                verifier=verifier,
                redirect=redirect,
                client_id=client_id,
                host=host,
                expires=time.monotonic()+600,
            )
            parameters = dict(
                client_id=client_id,
                ext_agent_host_id=host['host'],
                response_type='code',
                redirect_uri=redirect,
                scope=SCOPES,
                resource=API,
                state=state,
                nonce=nonce,
                code_challenge_method='S256',
                code_challenge=challenge,
            )
            if client_id == 'dynamic_agent_client':
                parameters['agent_name_hint'] = 'BugFixer'
            self.signin_stage = 'awaiting_callback'
            return AUTH+'/api/accounts/authorize?'+urlencode(parameters)
    def _save_host(self, host):
        temp = self.host_path.with_suffix('.partial')
        temp.write_text(json.dumps(host), encoding='utf-8')
        temp.replace(self.host_path)

    def complete(self, query):
        with self.lock:
            self.signin_error = None
            self.signin_stage = 'callback_state'
            try:
                self._complete(query)
                self.signin_stage = 'connected'
            except Exception as exc:
                # Do not include provider responses or credentials in the error
                messages = {
                    'callback_state': 'The sign-in request expired or did not match this server. Start a fresh sign-in without restarting BugFixer.',
                    'authorization': 'OpenAI did not return an authorized sign-in code. Try signing in again.',
                    'client_registration': 'OpenAI did not return the expected registered client ID. Start a fresh sign-in.',
                    'registration_storage': 'Could not save the local ChatGPT registration. Check permissions on the .bugfixer folder.',
                    'token_exchange': 'OpenAI token exchange failed. Start a fresh sign-in.',
                    'token_response': 'OpenAI returned an incomplete or invalid token response.',
                    'identity_verification': (
                        'ID token verification failed (signature, issuer, audience, nonce, clock, or signing '
                        'keys). Check Windows date/time and retry.'
                    ),
                    'account_identity': 'The returned account does not match the saved registration.',
                    'plan_permission': 'The token response did not grant the required ChatGPT plan permissions.',
                    'profile_storage': 'Could not save the verified local registration. Check permissions on the .bugfixer folder.',
                }
                message = messages.get(self.signin_stage, 'Unexpected local sign-in failure.')
                # _json creates only fixed, credential-free errors. Do not pass through arbitrary errors.
                if self.signin_stage == 'token_exchange' and isinstance(exc, OpenAITransportError):
                    message += ' '+str(exc)
                elif self.signin_stage == 'token_exchange' and isinstance(exc, OllamaError):
                    match = re.search(r'HTTP ([1-5][0-9]{2})\b', str(exc))
                    if match:
                        message += ' HTTP '+match.group(1)+'.'
                    else:
                        message += ' Network or response error.'
                if self.signin_stage == 'identity_verification':
                    if isinstance(exc, ImportError):
                        message = 'Authentication dependency missing. Run: python -m pip install -r requirements-web.txt'
                    else:
                        import jwt
                        for cls, reason in [
                            (jwt.ExpiredSignatureError, 'expired ID token'),
                            (jwt.ImmatureSignatureError, 'token timestamp is ahead of local clock'),
                            (jwt.InvalidAudienceError, 'audience mismatch'),
                            (jwt.InvalidIssuerError, 'issuer mismatch'),
                            (jwt.InvalidSignatureError, 'invalid signature'),
                            (jwt.MissingRequiredClaimError, 'required claim missing'),
                            (jwt.PyJWKClientError, 'could not retrieve or match signing keys'),
                        ]:
                            if isinstance(exc, cls):
                                message = 'ID token verification failed: '+reason+'. Check Windows time and retry.'
                                break
                        if isinstance(exc, OllamaError):
                            message = 'Could not retrieve OpenAI identity metadata. Check network access and retry.'
                self.signin_error = {'stage': self.signin_stage, 'message': message}
                raise SignInError(message) from None

    def _complete(self, query):
        pending_request = self.pending
        if (
            not pending_request
            or time.monotonic()>pending_request['expires']
            or not secrets.compare_digest(query.get('state', ''), pending_request['state'])
        ):
            raise ValueError('Invalid or expired sign-in request')
        self.pending = None
        self.signin_stage = 'authorization'
        if query.get('error') or not query.get('code'):
            raise ValueError('Sign-in was not authorized')
        self.signin_stage = 'client_registration'
        client_id = query.get('client_id') or pending_request['client_id']
        if (
            not client_id.startswith('oaiapp_')
            or pending_request['client_id'] != 'dynamic_agent_client' and client_id != pending_request['client_id']
        ):
            raise ValueError('Invalid client registration')
        # Persist the issued registration ID before exchange, as required for retrying an expired code.
        # It is not a credential or verified identity; no session is established here.
        self.signin_stage = 'registration_storage'
        pending_request['host']['client_id'] = client_id
        self._save_host(pending_request['host'])
        self.signin_stage = 'token_exchange'
        tokens = _json(
            AUTH+'/api/accounts/oauth/token',
            form=dict(
                grant_type='authorization_code',
                client_id=client_id,
                code=query['code'],
                code_verifier=pending_request['verifier'],
                redirect_uri=pending_request['redirect'],
                resource=API,
            ),
        )
        self.signin_stage = 'token_response'
        if not isinstance(tokens, dict) or not isinstance(tokens.get('id_token'), str) or not tokens['id_token']:
            raise ValueError('Missing ID token')
        self.signin_stage = 'identity_verification'
        claims = verify_identity(tokens['id_token'], client_id, pending_request['nonce'])
        self.signin_stage = 'account_identity'
        if pending_request['host'].get('subject') and claims['sub'] != pending_request['host']['subject']:
            raise ValueError('Account differs from saved registration')
        self.signin_stage = 'plan_permission'
        if not REQUIRED.issubset(set(tokens.get('scope', '').split())):
            raise ValueError('ChatGPT plan use was not authorized')
        self.signin_stage = 'token_response'
        if (
            not isinstance(tokens.get('access_token'), str)
            or not tokens['access_token']
            or int(tokens['expires_in']) <= 0
        ):
            raise ValueError('Invalid token response')
        session = dict(
            client_id=client_id,
            subject=claims['sub'],
            email=claims.get('email', ''),
            access=tokens['access_token'],
            refresh=tokens.get('refresh_token'),
            expires=time.monotonic()+int(tokens['expires_in']),
        )
        self.signin_stage = 'profile_storage'
        pending_request['host'].update(client_id=client_id, subject=claims['sub'])
        self._save_host(pending_request['host'])
        self.session = session
        self.catalog = []

    def status(self):
        with self.lock:
            return {
                'connected': bool(self.session),
                'email': self.session['email'] if self.session else None,
                'signin_error': self.signin_error,
                'signin_stage': self.signin_stage,
            }
    def access(self):
        with self.lock:
            session = self.session
            if not session:
                raise OllamaError('Connect your ChatGPT account first.')
            if time.monotonic() >= session['expires']-60:
                if not session['refresh']:
                    raise OllamaError('ChatGPT session expired; reconnect.')
                tokens = _json(
                    AUTH+'/api/accounts/oauth/token',
                    form=dict(
                        grant_type='refresh_token',
                        client_id=session['client_id'],
                        refresh_token=session['refresh'],
                        resource=API,
                    ),
                )
                if 'scope' in tokens and not REQUIRED.issubset(set(tokens['scope'].split())):
                    self.session = None
                    raise OllamaError('ChatGPT plan permission was removed.')
                session.update(
                    access=tokens['access_token'],
                    refresh=tokens.get('refresh_token', session['refresh']),
                    expires=time.monotonic()+int(tokens['expires_in']),
                )
            return session['access']
    def models(self):
        with self.lock:
            self.catalog = []
            result = _json(API+'/models', token=self.access())
            if not isinstance(result, dict) or not isinstance(result.get('models'), list):
                raise OllamaError('OpenAI returned an unexpected ChatGPT model catalog. Reconnect or check plan access.')
            self.catalog = [{
                'id': model_entry['slug'],
                'name': model_entry.get('display_name') or model_entry['slug'],
            } for model_entry in result['models'] if (
                isinstance(model_entry, dict)
                and model_entry.get('visibility') == 'list'
                and isinstance(model_entry.get('slug'), str)
                and model_entry['slug'].strip()
            )]
            return list(self.catalog)
    def disconnect(self):
        with self.lock:
            session = self.session
            self.session = None
            self.pending = None
            self.catalog = []
            self.signin_error = None
            self.signin_stage = 'idle'
            if not session or not session['refresh']:
                return False
            try:
                config = _json(AUTH+'/.well-known/openid-configuration')
                endpoint = config['revocation_endpoint']
                if not endpoint.startswith(AUTH+'/'):
                    return False
                with urlopen(
                    Request(
                        endpoint,
                        data=urlencode(dict(
                            token=session['refresh'],
                            token_type_hint='refresh_token',
                            client_id=session['client_id'],
                        )).encode(),
                        headers={'Content-Type': 'application/x-www-form-urlencoded'},
                    ),
                    timeout=15,
                    context=_tls_context(),
                ) as response:
                    return response.status == 200
            except (OSError, ValueError, KeyError, OllamaError):
                return False

# Only emit known machine-readable error codes and field names. Provider
# messages and arbitrary bodies can echo project data or credentials.
_INFERENCE_CODES = {
    'subscription_sharing_user_not_eligible',
    'subscription_sharing_usage_limit_exceeded',
    'subscription_sharing_usage_unavailable',
    'subscription_sharing_unsupported_capability',
    'subscription_sharing_route_not_supported',
    'subscription_sharing_invalid_user',
    'subscription_sharing_user_unavailable',
    'chatpass_v2_scope_not_authorized',
    'chatpass_v2_invalid_authorization_context',
    'invalid_request_error', 'invalid_request', 'invalid_type',
    'invalid_value', 'missing_required_parameter', 'unknown_parameter',
    'unsupported_parameter', 'unsupported_value', 'model_not_found',
    'context_length_exceeded', 'rate_limit_exceeded', 'server_error',
    'invalid_api_key', 'invalid_json', 'insufficient_quota',
}
_INFERENCE_FIELDS = {
    'input', 'model', 'instructions', 'store', 'stream', 'reasoning',
    'tools', 'tool_choice', 'service_tier', 'text', 'temperature',
    'max_output_tokens', 'previous_response_id', 'background',
    'conversation', 'metadata', 'prompt', 'top_p', 'truncation',
}

def response_body(model, text, *, instructions=None):
    """Use the same documented ChatGPT plan request shape for probes and agents."""
    body = dict(model=model, input=[{'role': 'user', 'content': text}], store=False, stream=True)
    if instructions is not None:
        body['instructions'] = instructions
    return body


def _inference_detail(value):
    if not isinstance(value, dict):
        return 'Response shape: non-object.'
    error = value.get('error')
    if not isinstance(error, dict):
        return 'Response shape: detail.' if 'detail' in value else 'Response shape: unrecognized.'
    parts = ['Response shape: error object.']
    code = error.get('code')
    if isinstance(code, str) and code in _INFERENCE_CODES:
        parts.append('Code: '+code+'.')
    elif code is not None:
        parts.append('Unrecognized provider error code (redacted).')
    param = error.get('param')
    if isinstance(param, str):
        # Nested field paths may include indices, but never arbitrary text.
        if (
            re.fullmatch(
                r'(?:input|tools)(?:\[\d{1,5}\]|\.(?:\d{1,5}|role|content|type|text|name|arguments|function))*',
                param,
            )
            or param in _INFERENCE_FIELDS
        ):
            parts.append('Parameter: '+param+'.')
        else:
            parts.append('Unrecognized parameter (redacted).')
    if code == 'subscription_sharing_usage_limit_exceeded':
        parts.append('Check ChatGPT Settings > Usage before sending new requests.')
    elif code == 'subscription_sharing_unsupported_capability':
        parts.append('The selected model or request capability is not supported for plan usage.')
    elif code == 'subscription_sharing_user_not_eligible':
        parts.append('Plan inference is unavailable for the selected account or workspace.')
    return ' '.join(parts)


def _inference_http_error(exc):
    parts = [f'ChatGPT inference failed (HTTP {exc.code}).']
    try:
        raw = exc.read(65537)
        if len(raw) > 65536:
            parts.append('Error response too large to inspect safely.')
        else:
            parts.append(_inference_detail(json.loads(raw)))
    except (OSError, ValueError, TypeError, http.client.HTTPException):
        parts.append('Error response was not readable JSON.')
    request_id = (exc.headers or {}).get('x-request-id') or (exc.headers or {}).get('openai-request-id')
    if isinstance(request_id, str) and re.fullmatch(r'req_[A-Za-z0-9_-]{6,100}', request_id):
        parts.append('Request ID: '+request_id+'.')
    return ' '.join(parts)

def stream_response(token, body):
    request = Request(
        API+'/responses',
        data=json.dumps(body).encode(),
        headers={
            'Authorization': 'Bearer '+token,
            'Content-Type': 'application/json',
            'Accept': 'text/event-stream',
            'Accept-Encoding': 'identity',
            'User-Agent': 'BugFixer',
        },
    )
    chunks = []
    completed = None
    data = []
    try:
        with urlopen(request, timeout=300, context=_tls_context()) as response:
            for line in response:
                line = line.decode('utf-8').rstrip('\r\n')
                if line.startswith('data:'):
                    data.append(line[5:].lstrip())
                elif not line and data:
                    event = json.loads('\n'.join(data))
                    data = []
                    kind = event.get('type')
                    if kind == 'response.output_text.delta':
                        chunks.append(event.get('delta', ''))
                    elif kind == 'response.failed':
                        raise OllamaError('ChatGPT response failed. '+_inference_detail(event.get('response')))
                    elif kind == 'response.incomplete':
                        raise OllamaError('ChatGPT response incomplete; no successful inference was recorded.')
                    elif kind == 'error':
                        raise OllamaError('ChatGPT stream error. '+_inference_detail({'error': event.get('error', event)}))
                    elif kind == 'response.completed':
                        completed = event.get('response', {})
                        break
    except HTTPError as e:
        raise OllamaError(_inference_http_error(e)) from None
    except (OSError, ValueError):
        raise OllamaError('ChatGPT inference connection interrupted or invalid stream.') from None
    if completed is None or completed.get('status', 'completed') != 'completed':
        raise OllamaError('ChatGPT stream ended without completion.')
    return ''.join(chunks), completed.get('usage') or {}

class ChatGPTModel:
    def __init__(self, model, session, trace=None, *, context=8192):
        # Limit for the evidence sent to the cloud model (not its context capacity)
        if type(context) is not int or not 4096 <= context <= 32768:
            raise ValueError('Context budget must be between 4096 and 32768')
        self.model = model
        self.session = session
        self.trace = trace
        self.context = context
        self.thinking = False
    def ask(self, system, payload):
        agent = next(
            (response for response in (
                'ManagerAgent',
                'ReproductionAgent',
                'DiagnosisAgent',
                'RepairAgent',
            ) if f'You are {response}' in system),
            'Model',
        )
        if self.trace:
            self.trace.log(
                agent,
                'model.request',
                'Prompt sent to ChatGPT',
                details={
                    'provider': 'chatgpt',
                    'model': self.model,
                    'system_prompt': system,
                    'user_payload': payload,
                    'thinking_requested': False,
                },
            )
        started = time.perf_counter()
        try:
            response_text, usage = stream_response(
                self.session.access(),
                response_body(
                    self.model,
                    json.dumps(payload, ensure_ascii=False),
                    instructions=system+'\nReturn ONLY one valid JSON object, without Markdown fences.',
                ),
            )
            parsed = json.loads(response_text)
            if not isinstance(parsed, dict):
                raise ValueError('Expected JSON object')
        except (OllamaError, ValueError) as exc:
            if self.trace:
                self.trace.log(
                    agent,
                    'model.error',
                    'ChatGPT request failed or returned invalid JSON',
                    status='ERROR',
                    details={'provider': 'chatgpt'},
                )
            if isinstance(exc, OllamaError):
                raise
            raise OllamaError('ChatGPT did not return a valid JSON object.') from None
        if self.trace:
            self.trace.log(
                agent,
                'model.response',
                'Model returned its findings',
                status='DONE',
                details={
                    'provider': 'chatgpt',
                    'parsed_response': parsed,
                    'raw_content': response_text,
                    'model_thinking': None,
                    'thinking_available': False,
                    'timing': {
                        'wall_seconds': round(time.perf_counter()-started, 2),
                        'prompt_tokens': usage.get('input_tokens'),
                        'output_tokens': usage.get('output_tokens'),
                    },
                },
            )
        return parsed
