from concurrent.futures import ThreadPoolExecutor
from threading import Event
import time

import pytest

from step_acceptance_budget import (
    AcceptanceBudget, AcceptanceBudgetStopped, equal_group_limits, metered_request, provider_usage,
)


def _reserve(budget, *, check_live=lambda: None, timeout=2):
    return budget.reserve({'messages': [], 'max_tokens': 500}, timeout=timeout,
                          check_live=check_live, run_id='synthetic-run')[0]


def _budget(path, *, tokens=7_000, calls=3):
    limits = equal_group_limits(total_calls=2*calls, total_tokens=2*tokens, group_seconds=10,
                                authorized_deadline=time.time()+30, now=time.time())
    return AcceptanceBudget(path, limits)


def test_groups_are_equal_and_do_not_share_spend(tmp_path):
    left, right = (_budget(tmp_path / f'{side}.json', calls=1) for side in ('before', 'after'))
    left.finish(_reserve(left), {'total_tokens': 340}, sent=True)
    with pytest.raises(AcceptanceBudgetStopped, match='CALL_LIMIT'):
        _reserve(left)
    assert _reserve(right) == 0
    assert left.data['limits']['calls'] == right.data['limits']['calls'] == 1
    assert left.data['actual_tokens'] == 340 and right.data['actual_tokens'] == 0
    with pytest.raises(FileExistsError):
        _budget(left.path)


def test_waiter_is_admitted_after_settlement(tmp_path):
    budget = _budget(tmp_path / 'ledger.json')
    first = _reserve(budget)
    waiting = Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_reserve, budget, check_live=waiting.set)
        assert waiting.wait(2) and not future.done()
        budget.finish(first, provider_usage({'usage': {'prompt_tokens': 100,
            'completion_tokens': 200, 'completion_tokens_details': {'reasoning_tokens': 30}}}), sent=True)
        second = future.result(timeout=2)
    assert budget.data['calls'][second]['waited_for_settlement'] is True
    assert budget.data['actual_tokens'] == 300
    assert budget.data['calls'][first]['usage']['completion_tokens_details']['reasoning_tokens'] == 30
    budget.finish(second, None, sent=False)
    assert budget.data['reserved_tokens'] == 0 and budget.data['remaining_tokens'] == 6700


def test_unknown_usage_consumes_reservation_and_settles_once(tmp_path):
    budget = _budget(tmp_path / 'ledger.json')
    index = _reserve(budget)
    reserved = budget.data['reserved_tokens']
    budget.finish(index, None, sent=True)
    assert budget.data['estimated_tokens'] == reserved
    assert budget.data['actual_tokens'] == budget.data['reserved_tokens'] == 0
    with pytest.raises(RuntimeError, match='ALREADY_SETTLED'):
        budget.finish(index, None, sent=True)
    with pytest.raises(AcceptanceBudgetStopped, match='TOKEN_LIMIT'):
        _reserve(budget)


def test_waiting_call_slot_is_released_if_transport_never_started(tmp_path):
    budget = _budget(tmp_path / 'ledger.json', calls=1)
    first = _reserve(budget)
    waiting = Event()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_reserve, budget, check_live=waiting.set)
        assert waiting.wait(2) and not future.done()
        budget.finish(first, None, sent=False)
        second = future.result(timeout=2)
    budget.finish(second, {'total_tokens': 100}, sent=True)
    assert budget.data['charged_calls'] == 1 and budget.data['remaining_calls'] == 0


def test_provider_overrun_keeps_actual_usage_and_stops_further_calls(tmp_path):
    budget = _budget(tmp_path / 'ledger.json')
    index = _reserve(budget)
    budget.finish(index, {'total_tokens': 7100}, sent=True)
    assert budget.data['actual_tokens'] == 7100
    with pytest.raises(AcceptanceBudgetStopped, match='PROVIDER_USAGE_OVERRUN'):
        _reserve(budget)


@pytest.mark.parametrize('deny_at', [1, 2, None])
def test_meter_releases_proven_pre_send_denial_but_charges_uncertain_timeout(tmp_path, deny_at):
    budget = _budget(tmp_path / 'ledger.json', calls=1)
    checks = 0

    def authorize():
        nonlocal checks
        checks += 1
        if checks == deny_at:
            raise RuntimeError('egress_budget_exceeded')

    kwargs = dict(payload={'messages': [], 'max_tokens': 500}, authorize=authorize)
    with pytest.raises(RuntimeError if deny_at else TimeoutError):
        with metered_request(budget, kwargs, check_live=lambda: None, run_id='synthetic-run'):
            kwargs['authorize']()
            kwargs['authorize']()
            raise TimeoutError('response usage is unknown')
    assert budget.data['reserved_tokens'] == 0
    if deny_at:
        assert budget.data['charged_calls'] == budget.data['estimated_tokens'] == 0
        assert budget.data['calls'][0]['status'] == 'blocked_before_transport'
        assert _reserve(budget) == 1
    else:
        assert budget.data['charged_calls'] == 1
        assert budget.data['estimated_tokens'] == budget.data['calls'][0]['reserved']


@pytest.mark.parametrize('stop', ['cancel', 'deadline'])
def test_waiter_stops_without_another_reservation(tmp_path, stop):
    budget = _budget(tmp_path / 'ledger.json')
    first = _reserve(budget)
    ready, cancelled = Event(), Event()

    def check_live():
        ready.set()
        if cancelled.is_set():
            raise RuntimeError('AGENT_CANCELLED')

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_reserve, budget, check_live=check_live, timeout=.15 if stop == 'deadline' else 2)
        assert ready.wait(2)
        if stop == 'cancel':
            cancelled.set()
        with pytest.raises(RuntimeError, match='AGENT_CANCELLED' if stop == 'cancel' else 'DEADLINE'):
            future.result(timeout=2)
    assert len(budget.data['calls']) == 1
    budget.finish(first, None, sent=True)
    assert budget.data['reserved_tokens'] == 0
