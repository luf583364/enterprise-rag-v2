"""No network: HTTP response bytes and provider calls are simulated."""
from hashlib import sha256
from http.client import HTTPResponse
from io import BytesIO
import json
import time
from types import SimpleNamespace

import pytest

from dsh_comparison_transport import _capture_http_error, _error_reason, install


def response(body, *, status=400, encoding='identity'):
    wire = (f'HTTP/1.1 {status} Test\r\nContent-Length: {len(body)}\r\n'
            f'Content-Encoding: {encoding}\r\nLocation: https://private.invalid\r\n\r\n').encode() + body
    value = HTTPResponse(SimpleNamespace(makefile=lambda *_: BytesIO(wire)))
    value.begin()
    return value


def test_capture_classifies_json_instruction_without_copying_error_body():
    raw = json.dumps({'error': {'code': 'echo-secret',
        'message': "Messages must contain the word JSON. Echo: user-private-prompt."}}).encode('utf-16')
    result = _capture_http_error(SimpleNamespace(_deadline=time.monotonic()+2), response(raw))
    assert result['http_status'] == 400 and result['reason'] == 'json_instruction_required'
    assert result['body_state'] == 'complete' and result['text_encoding'] == 'utf-16'
    assert result['body_sha256'] == sha256(raw).hexdigest()
    assert result['provider_code'] == 'unclassified' and len(result['provider_code_sha256']) == 64
    assert len(result['message_sha256']) == 64
    assert 'echo-secret' not in json.dumps(result) and 'user-private-prompt' not in json.dumps(result)


@pytest.mark.parametrize('status,code,message,reason', [
    (400, 'unsupported_parameter', '', 'unsupported_parameter'),
    (400, None, 'max_tokens must be between 1 and 16384', 'parameter_or_token_limit'),
    (429, None, '', 'rate_limit_or_quota'),
    (403, None, '', 'authentication_or_permission'),
    (500, None, 'arbitrary unrecognized failure', 'unclassified'),
])
def test_known_error_reasons_are_fixed(status, code, message, reason):
    assert _error_reason(status, code, message) == reason


def test_capture_bounds_encoded_response_and_does_not_read_redirect():
    connection = SimpleNamespace(_deadline=time.monotonic()+2)
    raw = b'x' * 8000
    result = _capture_http_error(connection, response(raw, encoding='gzip'))
    assert result['body_state'] == 'truncated' and result['body_bytes_captured'] == 4096
    assert result['body_sha256'] == sha256(raw[:4096]).hexdigest()
    assert result['content_encoding'] == 'gzip' and 'text_encoding' not in result
    redirect = response(b'private redirect body', status=302)
    redirect.read1 = lambda *_: pytest.fail('redirect body should not be read')
    assert _capture_http_error(connection, redirect) == {
        'http_status': 302, 'reason': 'redirect_rejected', 'body_state': 'not_read'}


def test_install_limits_capture_to_model_diagnostic_and_preserves_exception(tmp_path, monkeypatch):
    from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed, _PinnedHTTPConnection

    class Connection(_PinnedHTTPConnection):
        pass

    error = ProviderRequestFailed(http_status=400)
    bodies = []

    def getresponse(self):
        body = response(b'{"error":{"code":"invalid_request_error","message":"private upstream content"}}')
        bodies.append(body)
        return body

    def request(self, **kwargs):
        Connection('example.invalid', 443, '192.0.2.1', 2).getresponse()
        raise error

    monkeypatch.setattr(GovernedHttpClient, 'request_json', request)
    monkeypatch.setattr(_PinnedHTTPConnection, 'getresponse', getresponse)
    install(tmp_path)
    client = GovernedHttpClient()
    with pytest.raises(ProviderRequestFailed) as exc:
        client.request_json(payload={})
    assert exc.value is error and not (tmp_path/'model-wire.jsonl').exists()
    assert bodies[0].length > 0
    with pytest.raises(ProviderRequestFailed) as exc:
        client.request_json(payload={'messages': []})
    assert exc.value is error
    saved = (tmp_path/'model-wire.jsonl').read_text(encoding='utf-8')
    record = json.loads(saved)
    assert record['provider_failure']['provider_code'] == 'invalid_request_error'
    assert 'private upstream content' not in saved and 'private.invalid' not in saved
    for body in bodies:
        body.close()
