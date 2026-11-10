"""Test-only safe model wire projection; never headers, credentials, or reasoning."""
from contextvars import ContextVar
from hashlib import sha256
import json
import re
from threading import Lock
import time


_ERROR_BODY_LIMIT = 4096
_SAFE_PROVIDER_CODES = frozenset({
    'invalid_request_error', 'invalid_parameter', 'unsupported_parameter',
    'context_length_exceeded', 'rate_limit_exceeded', 'insufficient_quota',
    'invalid_api_key', 'authentication_error', 'permission_denied',
    'model_not_found', 'server_error', 'service_unavailable',
})
_FAILURE_RECORD = ContextVar('dsh_failure_record', default=None)


def _error_reason(status, code, message):
    if 300 <= status < 400:
        return 'redirect_rejected'
    if status == 429 or code in {'rate_limit_exceeded', 'insufficient_quota'}:
        return 'rate_limit_or_quota'
    if status in {401, 403} or code in {'invalid_api_key', 'authentication_error', 'permission_denied'}:
        return 'authentication_or_permission'
    if status in {400, 422}:
        if ('json' in message and re.search(r'\b(messages?|prompt)\b', message)
                and re.search(r'\b(must|required|need(?:s)? to)\b', message)
                and re.search(r'\b(contain|include|mention)\b', message)):
            return 'json_instruction_required'
        if code == 'unsupported_parameter' or re.search(
            r'(?:unsupported|unknown|unrecognized) (?:request )?(?:parameter|argument|field)'
            r'|(?:parameter|argument|field)[^.\r\n]{0,80}(?:not supported|is unsupported)', message,
        ):
            return 'unsupported_parameter'
        if code == 'context_length_exceeded' or (
            re.search(r'\b(max_tokens|max_completion_tokens|context length|token limit)\b', message)
            and re.search(r'\b(maximum|exceed\w*|between|at most|range|less than)\b', message)
        ):
            return 'parameter_or_token_limit'
    return 'unclassified'


def _capture_http_error(connection, response):
    status = response.status
    if 300 <= status < 400:
        return {'http_status': status, 'reason': 'redirect_rejected', 'body_state': 'not_read'}
    body = bytearray()
    encoding = response.getheader('Content-Encoding', 'identity').strip().lower()
    expected = response.length
    state = 'complete'
    try:
        while len(body) < _ERROR_BODY_LIMIT:
            if time.monotonic() >= connection._deadline:
                raise TimeoutError
            chunk = response.read1(_ERROR_BODY_LIMIT - len(body))
            if not chunk:
                break
            body.extend(chunk)
        if expected is not None and len(body) != expected:
            state = 'truncated' if len(body) == _ERROR_BODY_LIMIT else 'incomplete'
        elif expected is None and len(body) == _ERROR_BODY_LIMIT and not response.isclosed():
            state = 'limit_reached_unknown'
    except Exception:
        # The governed client still raises its original non-200 exception.
        state = 'read_error'
    result = {
        'http_status': status,
        'body_state': state,
        'body_bytes_captured': len(body),
        'body_sha256': sha256(body).hexdigest(),
        'content_encoding': encoding if encoding in {'identity', 'gzip', 'br', 'deflate', 'zstd'} else 'unknown',
    }
    code, message = None, ''
    if encoding == 'identity' and state == 'complete' and body:
        try:
            text_encoding = json.detect_encoding(body)
            text = body.decode(text_encoding)
            result['text_encoding'] = text_encoding
            value = json.loads(text)
            error = value.get('error', value) if isinstance(value, dict) else None
            if isinstance(error, dict):
                raw_code = error.get('code')
                if isinstance(raw_code, str) and raw_code.lower() in _SAFE_PROVIDER_CODES:
                    code = result['provider_code'] = raw_code.lower()
                elif type(raw_code) in {str, int}:
                    result['provider_code'] = 'unclassified'
                    result['provider_code_sha256'] = sha256(json.dumps(raw_code).encode()).hexdigest()
                if isinstance(error.get('message'), str):
                    message = error['message']
                    result['message_sha256'] = sha256(json.dumps(message).encode()).hexdigest()
        except (UnicodeError, ValueError, RecursionError):
            pass
    result['reason'] = _error_reason(status, code, message.lower())
    return result


def install(base):
    from app.application.orchestration.bounded_agent_online import CURRENT_RUN
    from app.infrastructure.governed_http import GovernedHttpClient, ProviderRequestFailed, _PinnedHTTPConnection
    original=GovernedHttpClient.request_json
    getresponse=_PinnedHTTPConnection.getresponse
    lock=Lock()

    def observed_response(connection):
        response = getresponse(connection)
        record = _FAILURE_RECORD.get()
        if record is not None and response.status != 200:
            try:
                record['provider_failure'] = _capture_http_error(connection, response)
            except Exception:
                record['provider_failure'] = {'http_status': response.status, 'body_state': 'capture_error'}
        return response

    def measured(self,*args,**kwargs):
        active=CURRENT_RUN.get();payload=kwargs.get('payload') or {}
        record=None
        if 'messages' in payload:
            record={'run_id':active[1] if active else None,'request_id':self.request_id,'started':time.time(),
                    'request':{k:payload[k] for k in ['model','messages','tools','tool_choice','temperature','max_tokens','thinking','reasoning_effort','response_format'] if k in payload}}
        token = _FAILURE_RECORD.set(record)
        try:
            result=original(self,*args,**kwargs)
            if record is not None:
                record['response']={'model':result.get('model'),'usage':result.get('usage'),
                    'choices':[{'finish_reason':x.get('finish_reason'),
                        'message':{k:v for k,v in x.get('message',{}).items() if k in ['role','content','tool_calls']}} for x in result.get('choices',[])]}
            return result
        except Exception as exc:
            if record is not None:
                record['error']=type(exc).__name__
                if isinstance(exc, ProviderRequestFailed) and exc.http_status is not None:
                    record.setdefault('provider_failure', {'http_status': exc.http_status})
            raise
        finally:
            _FAILURE_RECORD.reset(token)
            if record is not None:
                record['seconds']=time.time()-record['started']
                try:
                    with lock,(base/'model-wire.jsonl').open('a',encoding='utf-8') as stream:
                        stream.write(json.dumps(record,ensure_ascii=False)+'\n')
                except (OSError, ValueError, TypeError):
                    if 'error' not in record:
                        raise
    _PinnedHTTPConnection.getresponse=observed_response
    GovernedHttpClient.request_json=measured
