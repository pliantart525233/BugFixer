# Checking the connection to OpenAI

"""Credential-free network check. Does not read saved registration or sign in."""
# Imports
from .chatgpt import AUTH, _json, OpenAITransportError


def main():
    print('BugFixer HTTPS preflight (no credentials or repository data).')
    try:
        config = _json(AUTH+'/.well-known/openid-configuration')
        if not isinstance(config, dict) or config.get('issuer') != AUTH:
            print('FAIL: Unexpected OpenAI issuer metadata.')
            return 1
        print('PASS: OpenAI identity metadata retrieved over verified HTTPS.')
        print('This confirms basic connectivity, not OAuth authorization or token exchange.')
        return 0
    except OpenAITransportError as exc:
        print('FAIL: '+str(exc))
        return 1

if __name__ == '__main__':
    raise SystemExit(main())
