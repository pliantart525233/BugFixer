from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, MagicMock
from urllib.parse import parse_qs,urlparse
import json,re
from fastapi.testclient import TestClient
from bugfixer.chatgpt import ChatGPTSession, ChatGPTModel, stream_response, REQUIRED
from bugfixer.llm import OllamaError
from bugfixer.webapp import create_app
from bugfixer.trace import TraceRecorder

class ChatGPTTests(TestCase):
    def setUp(self):
        t=TemporaryDirectory(); self.addCleanup(t.cleanup); self.root=Path(t.name)
        self.session=ChatGPTSession(self.root/'host.json')
    def begin(self):
        return parse_qs(urlparse(self.session.begin('http://127.0.0.1:8765/auth/callback')).query)
    def test_pkce_state_and_denied_consent(self):
        q=self.begin(); self.assertEqual(q['client_id'],['dynamic_agent_client']); self.assertEqual(q['code_challenge_method'],['S256']); self.assertEqual(q['resource'],['https://api.openai.com/v1']); self.assertTrue(REQUIRED.issubset(set(q['scope'][0].split())))
        with self.assertRaises(ValueError): self.session.complete({'state':'wrong','code':'not-used'})
        with self.assertRaises(ValueError): self.session.complete({'state':q['state'][0],'error':'access_denied'})
        self.assertFalse(self.session.status()['connected'])
    def test_token_exchange_catalog_and_no_credentials_on_disk(self):
        q=self.begin(); tok={'id_token':'id-secret','access_token':'access-secret','refresh_token':'refresh-secret','scope':' '.join(REQUIRED),'expires_in':3600}
        with patch('bugfixer.chatgpt._json',return_value=tok) as http, patch('bugfixer.chatgpt.verify_identity',return_value={'sub':'example-user','email':'example@example.test'}):
            self.session.complete({'state':q['state'][0],'code':'auth-code','client_id':'oaiapp_test'})
            self.assertEqual(http.call_args.kwargs['form']['code_verifier'] is not None,True)
        self.assertTrue(self.session.status()['connected']); self.assertEqual(self.session.access(),'access-secret')
        self.assertNotIn('secret',self.session.host_path.read_text())
        with patch('bugfixer.chatgpt._json',return_value={'models':[{'slug':'gpt-test','display_name':'Test','visibility':'list'},{'slug':'hidden','visibility':'hidden'}]}):
            self.assertEqual(self.session.models(),[{'id':'gpt-test','name':'Test'}])
        self.session.session['expires']=0
        with patch('bugfixer.chatgpt._json',return_value={'access_token':'rotated','refresh_token':'new-refresh','expires_in':3600}): self.assertEqual(self.session.access(),'rotated')
        new=ChatGPTSession(self.session.host_path); self.assertEqual(parse_qs(urlparse(new.begin('http://127.0.0.1:9999/auth/callback')).query)['client_id'],['oaiapp_test'])
    def test_no_plan_permission(self):
        q=self.begin()
        with patch('bugfixer.chatgpt._json',return_value={'id_token':'id','scope':'openid'}),patch('bugfixer.chatgpt.verify_identity',return_value={'sub':'user'}):
            with self.assertRaises(ValueError): self.session.complete({'state':q['state'][0],'code':'code','client_id':'oaiapp_test'})
        self.assertFalse(self.session.status()['connected'])
    def test_stream_requires_completion(self):
        def fake(events):
            res=MagicMock(); res.__enter__.return_value=[(line+'\n').encode() for ev in events for line in ('data: '+json.dumps(ev),'')]; return res
        delta={'type':'response.output_text.delta','delta':'{"action":"finish"}'}
        with patch('bugfixer.chatgpt.urlopen',return_value=fake([delta,{'type':'response.completed','response':{'status':'completed','usage':{'input_tokens':10}}}])): self.assertEqual(stream_response('secret',{}),('{"action":"finish"}',{'input_tokens':10}))
        with patch('bugfixer.chatgpt.urlopen',return_value=fake([delta])):
            with self.assertRaises(OllamaError): stream_response('secret',{})
        with patch('bugfixer.chatgpt.urlopen',return_value=fake([delta,{'type':'response.failed'}])):
            with self.assertRaises(OllamaError): stream_response('secret',{})
    def test_model_contract_and_trace_no_tokens(self):
        self.session.access=lambda:'credential-secret'; trace=TraceRecorder(self.root)
        with patch('bugfixer.chatgpt.stream_response',return_value=('{"action":"finish"}',{'input_tokens':10,'output_tokens':4})) as send:
            self.assertEqual(ChatGPTModel('gpt-test',self.session,trace).ask('You are ManagerAgent',{'task':'test'}),{'action':'finish'})
            body=send.call_args.args[1]; self.assertFalse(body['store']);self.assertTrue(body['stream']);self.assertNotIn('temperature',body)
        self.assertNotIn('credential-secret',trace.path.read_text());self.assertFalse(trace.events[-1]['details']['thinking_available'])
    def test_web_requires_consent_and_known_model(self):
        repo=self.root/'repo';repo.mkdir();(repo/'x.py').write_text('x=1')
        with TestClient(create_app(self.root/'runs',chatgpt=self.session),base_url='http://127.0.0.1:8765') as c:
            self.assertEqual(c.get('/api/chatgpt/status').status_code,403)
            token=re.search(r'name="csrf-token" content="([^"]+)"',c.get('/').text)[1];h={'X-BugFixer-Token':token}
            data={'repo':str(repo),'bug':'test','provider':'chatgpt','model':'gpt-test'}
            self.assertEqual(c.post('/api/runs',json=data,headers=h).status_code,422)
            self.assertEqual(c.post('/api/runs',json={**data,'cloud_consent':True},headers=h).status_code,422)
            self.assertEqual(c.post('/api/chatgpt/connect',json={},headers={**h,'Origin':'http://evil.invalid'}).status_code,403)
            r=c.post('/api/chatgpt/connect',json={},headers=h); self.assertEqual(r.status_code,200);self.assertTrue(r.json()['url'].startswith('https://auth.openai.com/'))
            r=c.get('/auth/callback?state=wrong&code=secret',follow_redirects=False);self.assertEqual(r.status_code,303);self.assertEqual(r.headers['location'],'/?chatgpt=failed')
    def test_connection_probe_is_explicit_and_sends_no_repository(self):
        self.session.status=lambda:{'connected':True,'email':'test@example.test'}
        self.session.access=lambda:'secret-test-token'
        self.session.catalog=[{'id':'gpt-test','name':'Test GPT'}]
        with TestClient(create_app(self.root/'runs',chatgpt=self.session),base_url='http://127.0.0.1:8765') as c:
            token=re.search(r'name="csrf-token" content="([^"]+)"',c.get('/').text)[1];h={'X-BugFixer-Token':token}
            with patch('bugfixer.webapp.stream_response',return_value=('BugFixer connection works.',{})) as send:
                self.assertEqual(c.post('/api/chatgpt/test',json={'model':'unknown'},headers=h).status_code,422)
                send.assert_not_called()
                self.assertEqual(c.post('/api/chatgpt/test',json={'model':'gpt-test'}).status_code,403)
                r=c.post('/api/chatgpt/test',json={'model':'gpt-test'},headers=h)
                self.assertEqual(r.status_code,200);self.assertIn('inference succeeded',r.json()['message'])
                self.assertEqual(send.call_args.args[1],{'model':'gpt-test','input':[{'role':'user','content':'Reply with exactly: BugFixer connection works.'}],'store':False,'stream':True})
                self.assertNotIn('secret-test-token',r.text)
            with patch('bugfixer.webapp.stream_response',side_effect=OllamaError('ChatGPT inference failed (HTTP 403)')):
                r=c.post('/api/chatgpt/test',json={'model':'gpt-test'},headers=h);self.assertEqual(r.status_code,422);self.assertIn('HTTP 403',r.text)
    def test_catalog_rejects_unexpected_shape_and_clears_stale_models(self):
        self.session.access=lambda:'secret-test-token'
        self.session.catalog=[{'id':'stale','name':'Stale'}]
        with patch('bugfixer.chatgpt._json',return_value={'data':[]}):
            with self.assertRaises(OllamaError):self.session.models()
        self.assertEqual(self.session.catalog,[])
        with patch('bugfixer.chatgpt._json',return_value={'models':[]}):self.assertEqual(self.session.models(),[])

    def test_callback_diagnoses_exchange_and_preserves_issued_registration(self):
        q=self.begin()
        with patch('bugfixer.chatgpt._json',side_effect=OllamaError('OpenAI connection request failed (HTTP 400). Check your account or reconnect.')):
            with self.assertRaises(ValueError):
                self.session.complete({'state':q['state'][0],'code':'secret-code','client_id':'oaiapp_test'})
        status=self.session.status()
        self.assertFalse(status['connected'])
        self.assertEqual(status['signin_error']['stage'],'token_exchange')
        self.assertIn('HTTP 400',status['signin_error']['message'])
        self.assertNotIn('secret-code',json.dumps(status))
        self.assertEqual(self.begin()['client_id'],['oaiapp_test'])

    def test_callback_error_visible_and_credential_free(self):
        with TestClient(create_app(self.root/'runs',chatgpt=self.session),base_url='http://127.0.0.1:8765') as c:
            token=re.search(r'name="csrf-token" content="([^"]+)"',c.get('/').text)[1];h={'X-BugFixer-Token':token}
            r=c.post('/api/chatgpt/connect',json={},headers=h)
            q=parse_qs(urlparse(r.json()['url']).query)
            with patch('bugfixer.chatgpt._json',return_value={'id_token':'secret-token'}),patch('bugfixer.chatgpt.verify_identity',side_effect=ValueError('sensitive provider content')):
                r=c.get('/auth/callback',params={'state':q['state'][0],'code':'secret-code','client_id':'oaiapp_test'},follow_redirects=False)
            self.assertEqual(r.headers['location'],'/?chatgpt=failed')
            status=c.get('/api/chatgpt/status').json()
            self.assertFalse(status['connected'])
            self.assertEqual(status['signin_error']['stage'],'identity_verification')
            self.assertNotIn('secret',json.dumps(status))
            self.assertNotIn('sensitive provider content',json.dumps(status))

    def test_missing_dependency_preflight(self):
        from bugfixer.chatgpt import SignInError
        with TestClient(create_app(self.root/'runs',chatgpt=self.session),base_url='http://127.0.0.1:8765') as c:
            token=re.search(r'name="csrf-token" content="([^"]+)"',c.get('/').text)[1];h={'X-BugFixer-Token':token}
            with patch('bugfixer.chatgpt.check_auth_dependencies',side_effect=SignInError('Authentication dependency missing. Run: python -m pip install -r requirements-web.txt')):
                r=c.post('/api/chatgpt/connect',json={},headers=h)
            self.assertEqual(r.status_code,422)
            self.assertIn('pip install',r.text)

    def test_verify_real_signed_token_and_reject_wrong_nonce(self):
        import jwt,time
        from cryptography.hazmat.primitives.asymmetric import rsa
        from bugfixer.chatgpt import verify_identity, AUTH
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        now=int(time.time()); token=jwt.encode({'iss':AUTH,'aud':'oaiapp_test','sub':'user','nonce':'nonce','iat':now,'exp':now+60},key,algorithm='RS256',headers={'kid':'local-test'})
        with patch('bugfixer.chatgpt._json',return_value={'issuer':AUTH,'jwks_uri':AUTH+'/.well-known/jwks.json'}),patch('jwt.PyJWKClient') as jwks:
            jwks.return_value.get_signing_key_from_jwt.return_value.key=key.public_key()
            self.assertEqual(verify_identity(token,'oaiapp_test','nonce')['sub'],'user')
            with self.assertRaises(ValueError): verify_identity(token,'oaiapp_test','wrong')
            with self.assertRaises(jwt.InvalidAudienceError): verify_identity(token,'oaiapp_other','nonce')

    def test_transport_classification_does_not_expose_exception_payloads(self):
        import ssl,socket
        from urllib.error import URLError
        from bugfixer.chatgpt import _json,OpenAITransportError,AUTH
        for error, expected in [(URLError(ssl.SSLCertVerificationError('private-token')), 'certificate verification'),(URLError(socket.gaierror('private-token')),'DNS lookup'),(TimeoutError('private-token'),'timed out'),(ConnectionResetError('private-token'),'connection closed')]:
            with self.subTest(expected=expected),patch('bugfixer.chatgpt.urlopen',side_effect=error):
                with self.assertRaises(OpenAITransportError) as cm: _json(AUTH+'/api/accounts/oauth/token',form={'code':'private-token'})
                self.assertIn(expected,str(cm.exception)); self.assertNotIn('private-token',str(cm.exception))

    def test_transport_oauth_error_and_non_json_redaction(self):
        from io import BytesIO
        from urllib.error import HTTPError
        from bugfixer.chatgpt import _json,OpenAITransportError,AUTH
        url=AUTH+'/api/accounts/oauth/token'
        e=HTTPError(url,400,'bad',{},BytesIO(b'{"error":"invalid_grant","error_description":"private-code"}'))
        with patch('bugfixer.chatgpt.urlopen',side_effect=e):
            with self.assertRaises(OpenAITransportError) as cm: _json(url,form={'code':'private-code'})
        self.assertIn('invalid_grant',str(cm.exception));self.assertNotIn('private-code',str(cm.exception))
        fake=MagicMock();fake.__enter__.return_value.headers={};fake.__enter__.return_value.read.return_value=b'<html>private-code</html>'
        with patch('bugfixer.chatgpt.urlopen',return_value=fake):
            with self.assertRaises(OpenAITransportError) as cm: _json(url)
        self.assertIn('HTML instead of JSON',str(cm.exception));self.assertNotIn('private-code',str(cm.exception))

    def test_transport_detail_visible_in_callback(self):
        from bugfixer.chatgpt import OpenAITransportError
        q=self.begin()
        with patch('bugfixer.chatgpt._json',side_effect=OpenAITransportError('TLS certificate verification failed.')):
            with self.assertRaises(ValueError): self.session.complete({'state':q['state'][0],'code':'secret-code','client_id':'oaiapp_test'})
        self.assertIn('TLS certificate verification failed',self.session.status()['signin_error']['message'])

    def test_tls_validation_remains_enabled(self):
        import ssl
        from bugfixer.chatgpt import _tls_context
        ctx=_tls_context(); self.assertEqual(ctx.verify_mode,ssl.CERT_REQUIRED);self.assertTrue(ctx.check_hostname)

    def test_documented_inference_body_on_wire(self):
        from bugfixer.chatgpt import response_body, API
        res=MagicMock()
        events=[{'type':'response.output_text.delta','delta':'OK'}, {'type':'response.completed','response':{'status':'completed'}}]
        res.__enter__.return_value=[(line+'\n').encode() for ev in events for line in ('data: '+json.dumps(ev),'')]
        with patch('bugfixer.chatgpt.urlopen',return_value=res) as send:
            self.assertEqual(stream_response('test-token',response_body('gpt-test','probe')),('OK',{}))
            request=send.call_args.args[0]
            self.assertEqual(request.full_url,API+'/responses')
            self.assertEqual(request.get_method(),'POST')
            self.assertEqual(json.loads(request.data),{'model':'gpt-test','input':[{'role':'user','content':'probe'}],'store':False,'stream':True})

    def test_inference_http_errors_safe_and_specific(self):
        from io import BytesIO
        from urllib.error import HTTPError
        from bugfixer.chatgpt import response_body, API
        body={'error':{'code':'subscription_sharing_unsupported_capability','param':'input','message':'private-project-text'}}
        err=HTTPError(API+'/responses',400,'bad',{'x-request-id':'req_123456789'},BytesIO(json.dumps(body).encode()))
        with patch('bugfixer.chatgpt.urlopen',side_effect=err):
            with self.assertRaises(OllamaError) as cm: stream_response('secret',response_body('gpt-test','probe'))
        msg=str(cm.exception)
        for expected in ['HTTP 400','subscription_sharing_unsupported_capability','Parameter: input','req_123456789']:
            self.assertIn(expected,msg)
        self.assertNotIn('private-project-text',msg)
        self.assertNotIn('secret',msg)

    def test_inference_unknown_fields_and_detail_not_leaked(self):
        from bugfixer.chatgpt import _inference_detail
        for body in [{'detail':'secret-project'}, {'error':{'code':'secret-code','param':'secret-param','message':'secret-message'}}]:
            self.assertNotIn('secret',_inference_detail(body))

    def test_stream_usage_limit_reported_not_success(self):
        ev={'type':'response.failed','response':{'error':{'code':'subscription_sharing_usage_limit_exceeded','message':'secret-message'}}}
        res=MagicMock(); res.__enter__.return_value=[('data: '+json.dumps(ev)+'\n').encode(),b'\n']
        with patch('bugfixer.chatgpt.urlopen',return_value=res):
            with self.assertRaises(OllamaError) as cm: stream_response('secret-token',{})
        self.assertIn('subscription_sharing_usage_limit_exceeded',str(cm.exception))
        self.assertNotIn('secret',str(cm.exception))
