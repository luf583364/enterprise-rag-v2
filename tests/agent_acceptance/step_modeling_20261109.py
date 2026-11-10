"""Authorized two-run comparison, reusing the existing upload/analysis harness."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import time
from urllib.parse import urlsplit

import attachment_round_20261109 as harness
from step_acceptance_budget import (
    AcceptanceBudget, AcceptanceBudgetStopped, equal_group_limits, metered_request, provider_usage,
)

ROOT = harness.ROOT
BASE = ROOT / 'tests/attachment_budget_20261109'
BASELINE = ROOT / 'docs/reports/step-modeling-20261109/budget-before'
FILES = (
    'apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py',
    'apps/api/app/infrastructure/llm/model_access_generator.py',
    'apps/api/app/infrastructure/llm/model_runtime_scope.py',
)


def prepare(limits, *, host, models):
    BASE.mkdir()
    (BASE / '.gitignore').write_text('*\n', encoding='utf-8')
    harness.BASE = BASE / 'after'
    harness.WS = harness.BASE / 'ws'
    harness.prepare()
    before = BASE / 'before/ws'
    shutil.copytree(harness.WS, before)
    for name in FILES:
        shutil.copy2(BASELINE / Path(name).name, before / name)
    (BASE / 'authorization.json').write_text(json.dumps({
        'limits': limits, 'host': host, 'models': models,
    }, indent=2), encoding='utf-8')


def serve(label):
    harness.BASE = BASE / label
    harness.BASE.mkdir(exist_ok=True)
    harness.WS = BASE / label / 'ws'
    authorization = json.loads((BASE / 'authorization.json').read_text(encoding='utf-8'))
    import dsh_comparison_transport
    original_install = dsh_comparison_transport.install

    def install(output):
        original_install(output)
        from app.application.orchestration.bounded_agent_online import CURRENT_RUN
        from app.domain.observability.model_calls import remaining_model_request_seconds
        from app.infrastructure.governed_http import GovernedHttpClient
        original_json = GovernedHttpClient.request_json
        original_stream = GovernedHttpClient.stream_json
        budget = AcceptanceBudget(output / 'budget.json', authorization['limits'])

        def admit(url, kwargs):
            payload = kwargs.get('payload') or {}
            destination = urlsplit(url)
            if (destination.scheme != 'https' or destination.netloc != authorization['host']
                    or not destination.path.endswith('/chat/completions')
                    or payload.get('model') not in authorization['models']):
                raise AcceptanceBudgetStopped('RECIPIENT_OR_MODEL_NOT_AUTHORIZED')
            active = CURRENT_RUN.get()
            return metered_request(budget, kwargs, check_live=remaining_model_request_seconds,
                                   run_id=active[1] if active else None)

        def bounded_json(client, policy, url, **kwargs):
            with admit(url, kwargs) as call:
                response = original_json(client, policy, url, **kwargs)
                call['usage'] = provider_usage(response)
                return response

        def bounded_stream(client, policy, url, **kwargs):
            with admit(url, kwargs) as call, closing(original_stream(client, policy, url, **kwargs)) as frames:
                final_usage = None
                for response in frames:
                    usage = provider_usage(response)
                    if usage is not None:
                        final_usage = usage
                    yield response
                call['usage'] = final_usage

        GovernedHttpClient.request_json = bounded_json
        GovernedHttpClient.stream_json = bounded_stream

    dsh_comparison_transport.install = install
    import uvicorn
    run = uvicorn.run
    uvicorn.run = lambda app, **kwargs: run(app, **{**kwargs, 'port': 5149})
    harness.serve('result')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    preparation = commands.add_parser('prepare')
    preparation.add_argument('--calls', type=int, required=True)
    preparation.add_argument('--tokens', type=int, required=True)
    preparation.add_argument('--group-seconds', type=int, required=True)
    preparation.add_argument('--deadline', type=float, required=True)
    preparation.add_argument('--host', required=True)
    preparation.add_argument('--models', nargs='+', required=True)
    commands.add_parser('before')
    commands.add_parser('after')
    args = parser.parse_args()
    if args.command == 'prepare':
        prepare(equal_group_limits(total_calls=args.calls, total_tokens=args.tokens,
            group_seconds=args.group_seconds, authorized_deadline=args.deadline, now=time.time()),
            host=args.host, models=args.models)
    else:
        serve(args.command)
