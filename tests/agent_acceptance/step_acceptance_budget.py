"""The isolated attachment comparison's provider ledger, one process per arm."""

import json
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Condition


class AcceptanceBudgetStopped(RuntimeError):
    code = 'MODEL_REQUEST_BUDGET_EXCEEDED'


def equal_group_limits(*, total_calls, total_tokens, group_seconds, authorized_deadline, now):
    if min(total_calls // 2, total_tokens // 2, group_seconds) < 1:
        raise ValueError('authorization must cover both groups')
    if now + 2 * group_seconds > authorized_deadline:
        raise ValueError('authorization window cannot cover both groups')
    return {'calls': total_calls // 2, 'tokens': total_tokens // 2,
            'seconds': group_seconds, 'authorized_deadline': authorized_deadline}


def provider_usage(response):
    """Keep reported counts, including cache and reasoning, separate from estimates."""
    usage = response.get('usage')
    if not isinstance(usage, dict):
        return None
    total = usage.get('total_tokens')
    if type(total) is not int or total < 0:
        prompt, output = usage.get('prompt_tokens'), usage.get('completion_tokens')
        if not all(type(n) is int and n >= 0 for n in (prompt, output)):
            return None
        total = prompt + output
    return {**usage, 'total_tokens': total}


class AcceptanceBudget:
    def __init__(self, path, limits, *, clock=time.time):
        self.path = Path(path)
        self.clock = clock
        self.condition = Condition()
        self.deadline = None
        if clock() + limits['seconds'] > limits['authorized_deadline']:
            raise AcceptanceBudgetStopped('GROUP_WINDOW_UNAVAILABLE')
        self.data = dict(limits=limits, deadline=self.deadline, calls=[],
                         actual_tokens=0, estimated_tokens=0, reserved_tokens=0,
                         remaining_tokens=limits['tokens'], charged_calls=0, reserved_calls=0,
                         remaining_calls=limits['calls'], stops=[])
        # Refuse process reuse even if the previous process crashed mid-request.
        with self.path.open('x', encoding='utf-8') as handle:
            json.dump(self.data, handle)

    def _save(self):
        data = self.data
        data['remaining_tokens'] = (data['limits']['tokens'] - data['actual_tokens']
                                    - data['estimated_tokens'] - data['reserved_tokens'])
        data['remaining_calls'] = data['limits']['calls'] - data['charged_calls'] - data['reserved_calls']
        pending = self.path.with_suffix('.tmp')
        pending.write_text(json.dumps(data, indent=2), encoding='utf-8')
        pending.replace(self.path)

    def reserve(self, payload, *, timeout, check_live, run_id):
        # This gate supports the approved OpenAI-compatible JSON chat traffic.
        output = payload.get('max_tokens')
        if type(output) is not int or output < 1 or not isinstance(payload.get('messages'), list):
            raise AcceptanceBudgetStopped('UNMETERED_REQUEST')
        raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
        input_bound = len(raw) + 512 * len(payload['messages']) + 4096
        reserve = input_bound + output
        started = time.perf_counter()
        waited_for_settlement = False
        with self.condition:
            if not run_id or self.data.setdefault('run_id', run_id) != run_id:
                raise AcceptanceBudgetStopped('MODEL_CALL_OUTSIDE_COMPARISON_RUN')
            while True:
                try:
                    live_seconds = check_live()
                except Exception as exc:
                    self.data['stops'].append(dict(reason='REQUEST_NO_LONGER_LIVE',
                        error_type=type(exc).__name__, at=self.clock(),
                        waited_seconds=time.perf_counter()-started))
                    self._save()
                    raise
                now = self.clock()
                data = self.data
                if self.deadline is None:
                    deadline = now + data['limits']['seconds']
                    if deadline > data['limits']['authorized_deadline']:
                        raise AcceptanceBudgetStopped('GROUP_WINDOW_UNAVAILABLE')
                    self.deadline = data['deadline'] = deadline
                waited = time.perf_counter() - started
                remaining = min(self.deadline - now, timeout - waited)
                if live_seconds is not None:
                    remaining = min(remaining, live_seconds)
                if remaining <= 0:
                    reason = 'DEADLINE'
                elif data.get('overrun'):
                    reason = 'PROVIDER_USAGE_OVERRUN'
                elif data['charged_calls'] >= data['limits']['calls']:
                    reason = 'CALL_LIMIT'
                elif reserve > data['remaining_tokens'] + data['reserved_tokens']:
                    reason = 'TOKEN_LIMIT'
                elif data['remaining_calls'] > 0 and reserve <= data['remaining_tokens']:
                    index = len(data['calls'])
                    data['calls'].append(dict(index=index, status='reserved', reserved=reserve,
                        model=payload.get('model'), output_cap=output, input_bound=input_bound,
                        waited_seconds=waited, waited_for_settlement=waited_for_settlement, started_at=now))
                    data['reserved_tokens'] += reserve
                    data['reserved_calls'] += 1
                    self._save()
                    return index, remaining
                else:
                    # Settlement wakes immediately. Periodic blocking checks honor the
                    # existing cancellation latch, which has no condition notification.
                    waited_for_settlement = True
                    self.condition.wait(min(remaining, .25))
                    continue
                data['stops'].append(dict(reason=reason, reserve=reserve, at=now,
                                          waited_seconds=waited))
                self._save()
                raise AcceptanceBudgetStopped(reason)

    def finish(self, index, usage, *, sent):
        with self.condition:
            data = self.data
            call = data['calls'][index]
            if call['status'] != 'reserved':
                raise RuntimeError('ACCEPTANCE_USAGE_ALREADY_SETTLED')
            data['reserved_tokens'] -= call['reserved']
            data['reserved_calls'] -= 1
            data['charged_calls'] += int(sent)
            if not sent:
                call['status'] = 'blocked_before_transport'
            elif usage is None:
                call['status'] = 'estimated'
                data['estimated_tokens'] += call['reserved']
            else:
                call.update(status='actual', usage=usage)
                data['actual_tokens'] += usage['total_tokens']
                if usage['total_tokens'] > call['reserved']:
                    data['overrun'] = True
            call['finished_at'] = self.clock()
            self._save()
            self.condition.notify_all()


@contextmanager
def metered_request(budget, kwargs, *, check_live, run_id):
    authorize = kwargs['authorize']
    index, remaining = budget.reserve(kwargs['payload'], timeout=kwargs.get('timeout', 10),
                                      check_live=check_live, run_id=run_id)
    attempt = {'usage': None, 'sent': False}

    def authorize_before_send():
        try:
            authorize()
        except BaseException:
            # GovernedHttpClient invokes authorize before writing the request.
            attempt['sent'] = False
            raise

    try:
        live = check_live()
        remaining = min(remaining, budget.deadline - budget.clock())
        if live is not None:
            remaining = min(remaining, live)
        if remaining <= 0:
            raise AcceptanceBudgetStopped('DEADLINE')
        kwargs['timeout'] = remaining
        kwargs['authorize'] = authorize_before_send
        attempt['sent'] = True
        yield attempt
    finally:
        budget.finish(index, attempt['usage'], sent=attempt['sent'])
