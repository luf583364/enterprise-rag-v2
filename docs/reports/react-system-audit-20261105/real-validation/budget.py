"""One explicitly authorized validation window; no prompts or credentials in the ledger."""
from contextlib import contextmanager
from datetime import UTC, datetime
import json
from pathlib import Path
from threading import RLock


START = datetime.fromisoformat('2026-11-05T12:10:16+00:00')
DEADLINE = datetime.fromisoformat('2026-11-05T12:55:16+00:00')


class ValidationStopped(RuntimeError):
    pass


class Budget:
    def __init__(self, path, *, clock=lambda: datetime.now(UTC), limits=(12, 80, 200000)):
        self.path, self.clock = Path(path), clock
        self.max_tasks, self.max_calls, self.max_tokens = limits
        self.lock = RLock()
        self.data = {'started_at': START.isoformat(), 'deadline': DEADLINE.isoformat(),
                     'tasks': [], 'calls': [], 'charged_tokens': 0, 'reserved_tokens': 0,
                     'stop_reason': None}
        self.active_task = None
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
            if any(call['status'] == 'reserved' for call in self.data['calls']):
                self.stop('UNKNOWN_USAGE_AFTER_PROCESS_RESTART')

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        temp.replace(self.path)

    def stop(self, reason):
        self.data['stop_reason'] = self.data['stop_reason'] or reason
        self.save()

    def require_live(self):
        now = self.clock()
        if not START <= now < DEADLINE:
            self.stop('AUTHORIZED_WINDOW_CLOSED')
        if self.data['stop_reason']:
            raise ValidationStopped(self.data['stop_reason'])

    @contextmanager
    def task(self, task_id):
        with self.lock:
            self.require_live()
            if self.active_task is not None or task_id in self.data['tasks']:
                raise ValidationStopped('TASK_ID_OR_CONCURRENCY_CONFLICT')
            if len(self.data['tasks']) >= self.max_tasks:
                self.stop('AUTHORIZED_TASK_LIMIT')
                raise ValidationStopped('AUTHORIZED_TASK_LIMIT')
            self.data['tasks'].append(task_id)
            self.active_task = task_id
            self.save()
        try:
            yield
        finally:
            self.active_task = None

    def reserve(self, payload):
        """Conservative byte bound plus framing, including tools and output reservation."""
        with self.lock:
            self.require_live()
            if self.active_task is None:
                raise ValidationStopped('MODEL_CALL_OUTSIDE_AUTHORIZED_TASK')
            output = payload.get('max_tokens')
            if type(output) is not int or not 0 < output <= 4096:
                raise ValidationStopped('VALIDATION_OUTPUT_CAP_REQUIRED')
            raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
            upper = len(raw) + 512 * len(payload.get('messages', ())) + 4096
            reserve = upper + output
            if len(self.data['calls']) >= self.max_calls:
                self.stop('AUTHORIZED_REQUEST_LIMIT')
                raise ValidationStopped('AUTHORIZED_REQUEST_LIMIT')
            if self.data['charged_tokens'] + self.data['reserved_tokens'] + reserve > self.max_tokens:
                self.stop('AUTHORIZED_TOTAL_TOKEN_RESERVATION')
                raise ValidationStopped('AUTHORIZED_TOTAL_TOKEN_RESERVATION')
            index = len(self.data['calls'])
            self.data['calls'].append({'index': index, 'task': self.active_task,
                'model': payload.get('model'), 'reserved_tokens': reserve, 'input_upper_bound': upper,
                'output_cap': output, 'status': 'reserved', 'started_at': self.clock().isoformat()})
            self.data['reserved_tokens'] += reserve
            self.save()
            return index

    def finish(self, index, usage):
        with self.lock:
            call = self.data['calls'][index]
            if call['status'] != 'reserved':
                raise ValidationStopped('USAGE_ALREADY_RECORDED')
            total = usage.get('total_tokens') if isinstance(usage, dict) else None
            if total is None and isinstance(usage, dict):
                first = usage.get('prompt_tokens', usage.get('input_tokens'))
                second = usage.get('completion_tokens', usage.get('output_tokens'))
                if type(first) is int and type(second) is int and first >= 0 and second >= 0:
                    total = first + second
            if type(total) is not int or total < 0:
                call.update(status='unknown_usage', finished_at=self.clock().isoformat())
                self.stop('UNKNOWN_PROVIDER_USAGE')
                raise ValidationStopped('UNKNOWN_PROVIDER_USAGE')
            self.data['reserved_tokens'] -= call['reserved_tokens']
            self.data['charged_tokens'] += total
            call.update(status='known_usage', actual_tokens=total, finished_at=self.clock().isoformat())
            if total > call['reserved_tokens']:
                self.stop('PROVIDER_USAGE_EXCEEDED_RESERVATION')
            self.save()


@contextmanager
def governed_transport_budget(budget, *, allowed_models):
    """Keep the existing provider, destination pinning and authorize callbacks intact."""
    from unittest.mock import patch
    from app.infrastructure.governed_http import GovernedHttpClient
    from app.infrastructure.llm.model_access_generator import PublishedModelGenerator

    original_json = GovernedHttpClient.request_json
    original_stream = GovernedHttpClient.stream_json
    original_prepare = PublishedModelGenerator._prepare

    def prepare(self, prompt, max_tokens, **kwargs):
        return original_prepare(self, prompt, min(max_tokens or 4096, 4096), **kwargs)

    def admit(kwargs):
        payload = kwargs.get('payload', {})
        if payload.get('model') not in allowed_models or 'messages' not in payload:
            raise ValidationStopped('EGRESS_MODEL_OR_KIND_NOT_AUTHORIZED')
        index = budget.reserve(payload)
        remaining = (DEADLINE-budget.clock()).total_seconds()
        kwargs['timeout'] = min(kwargs.get('timeout', remaining), remaining)
        return index

    def request_json(self, policy, url, **kwargs):
        index = admit(kwargs)
        usage = None
        try:
            response = original_json(self, policy, url, **kwargs)
            usage = response.get('usage')
            return response
        finally:
            budget.finish(index, usage)

    def stream_json(self, policy, url, **kwargs):
        index = admit(kwargs)
        usage = None
        try:
            for response in original_stream(self, policy, url, **kwargs):
                if isinstance(response.get('usage'), dict):
                    usage = response['usage']
                yield response
        finally:
            budget.finish(index, usage)

    with patch.object(PublishedModelGenerator, '_prepare', prepare), \
         patch.object(GovernedHttpClient, 'request_json', request_json), \
         patch.object(GovernedHttpClient, 'stream_json', stream_json):
        yield
