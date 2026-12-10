"""Task-local bounded acceptance adapter. `check` performs no HTTP or authorization."""
import argparse
from datetime import datetime, UTC
from hashlib import sha256
from pathlib import Path
import re
import sys

import seams50_business as business
from semantic_focus46_execute import load_repair_suite, may_continue_case

old = business.old
E = business.E
READ = business.read
CONFIG = business.config
BATCH = 'seams53'
LIMITS = {'initial': 20, 'repair': 20, 'business': 8}


def read(name):
    return old.read(E/name)


def authority(*, live=True):
    window = read(BATCH+'-authorized-window.json')
    assert window.get('authorized') is True and window.get('approval_reference')
    assert window['verification_calls_limit'] == 20
    assert window['repair_verification_calls_limit'] == 20
    assert window['business_requests_limit'] == 8 and window['business_diagnostic_only'] is True
    start, stop, end = (datetime.fromisoformat(window[k]) for k in ('approved_at','last_new_task_at','expires_at'))
    assert start.tzinfo and stop.tzinfo and end.tzinfo
    assert 0 < (stop-start).total_seconds() <= 4800 and (end-stop).total_seconds() >= 600
    assert (end-start).total_seconds() <= 5400
    if live:
        assert window['status'] == 'authorized_new_window' and start <= datetime.now(UTC) < stop
    return window


def check_repair_id(mode, value):
    if mode == 'repair':
        assert value and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,31}', value)
    else:
        assert value is None


def evidence_hashes(values):
    assert values
    for relative, digest in values.items():
        path = (old.ROOT/relative).resolve(strict=True)
        assert path.is_relative_to(old.ROOT.resolve())
        assert sha256(path.read_bytes()).hexdigest() == digest


def impact_check(plan, impact):
    assert impact['approved_by_root'] is True and impact['candidate_version'] == plan['source_version']
    prior = impact['baseline_candidate_version']
    assert prior != plan['source_version']
    before = {i['path']:i['sha256'] for i in plan['source_versions'][prior]}
    after = {i['path']:i['sha256'] for i in plan['source_manifest']}
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    assert changed and set(impact['changed_source_paths']) == changed
    evidence_hashes(impact['first_deviation_evidence_sha256'])


def reserve(key, kind, maximum, plan, impact=None):
    """Reuse the existing lock/write mechanism; unknown supplier counts stay charged."""
    window = authority()
    assert kind in LIMITS and type(maximum) is int and 0 < maximum <= LIMITS[kind]
    initial_selection = (BATCH == 'seams55' and impact is not None
                         and impact.get('validation_kind') == 'initial_configuration_qualification')
    if initial_selection:
        assert kind == 'initial', 'Initial selections cannot bypass repair impact requirements'
        assert impact['approved_by_root'] is True and impact['candidate_version'] == plan['source_version']
    elif kind == 'repair' or impact is not None:
        impact_check(plan, impact)
    target = E/(BATCH+'-total-ledger.json')
    with old.ledger_lock(BATCH+'-total'):
        ledger = old.read(target) if target.exists() else {
            'approval_reference':window['approval_reference'], 'approved_at':window['approved_at'],
            'last_new_task_at':window['last_new_task_at'], 'expires_at':window['expires_at'],
            'limits':LIMITS, 'entries':[], 'diagnostic_only':True, 'cannot_release':True}
        for field in ('approval_reference','approved_at','last_new_task_at','expires_at'):
            assert ledger[field] == window[field]
        assert ledger['limits'] == LIMITS
        assert all(item['state'] == 'settled' for item in ledger['entries']), 'Unresolved prior operation: inspect and clean up first'
        assert not any(item['key'] == key for item in ledger['entries']), 'No duplicate dispatch or reservation reset'
        if impact is not None and 'case_ids' in impact:
            for item in ledger['entries']:
                if item.get('impact') and 'case_ids' in item['impact'] and item['candidate_version'] == plan['source_version']:
                    if item.get('not_dispatched') is True and item['charged'] == 0:
                        continue  # Audited setup failure consumed no model judgement; retain the original entry.
                    assert not set(item['impact']['case_ids']) & set(impact['case_ids']), 'No same-version semantic rerun'
        if kind == 'business' and impact is not None:
            previous = [i for i in ledger['entries'] if i['kind'] == 'business']
            if not any(i['key'].rsplit('-',1)[0] == key.rsplit('-',1)[0] for i in previous):
                assert previous and previous[-1]['candidate_version'] == impact['baseline_candidate_version']
                assert previous[-1]['candidate_version'] != plan['source_version'], 'No unchanged business restart'
        charged = sum(item['charged'] for item in ledger['entries'] if item['kind'] == kind)
        assert charged + maximum <= LIMITS[kind], 'Shared window budget exhausted'
        ledger['entries'].append({'key':key, 'kind':kind, 'reserved':maximum, 'charged':maximum,
            'state':'reserved', 'candidate_version':plan['source_version'], 'impact':impact})
        old.write(target, ledger)


def settle(key, *, receipt=None, business_terminal=False):
    target = E/(BATCH+'-total-ledger.json')
    if not target.exists(): return
    with old.ledger_lock(BATCH+'-total'):
        ledger = old.read(target)
        item = next((i for i in ledger['entries'] if i['key'] == key), None)
        if item is None or item['state'] == 'settled': return
        if item['kind'] == 'business':
            if not business_terminal: return
        else:
            if not receipt or receipt.get('diagnostic_exit_code') != 0: return
            if not receipt.get('temporary_capability_absent'): return
            if {i['grant_id'] for i in receipt['grants']} != {i['grant_id'] for i in receipt['revoked']}: return
            calls = receipt.get('provider_calls')
            if type(calls) is not int or not 0 < calls <= item['reserved']: return
            item['charged'] = calls
        item['state'] = 'settled'
        old.write(target, ledger)


def reconcile(path):
    """Local recovery evidence closes a stopped reservation; unknown cost is never refunded."""
    review = old.read(path)
    assert review['approved_by_root'] is True and review['controls_safe_to_continue'] is True
    assert review['owned_runs_terminal'] is True and review['cleanup_confirmed'] is True
    evidence_hashes(review['evidence_sha256'])
    target = E/(BATCH+'-total-ledger.json')
    with old.ledger_lock(BATCH+'-total'):
        ledger = old.read(target)
        assert review['approval_reference'] == ledger['approval_reference']
        item = next(i for i in ledger['entries'] if i['key'] == review['key'])
        assert item['state'] == 'reserved'
        calls = review.get('actual_supplier_calls')
        if review.get('not_dispatched') is True:
            assert item['kind'] in ('initial','repair') and type(calls) is int and calls == 0
            assert review['dispatch_failure_stage'] == 'before_phase_receipt_and_client_creation'
            assert re.fullmatch(re.escape(BATCH)+r'-(initial|repair)-[a-z0-9][a-z0-9-]{0,31}', item['key'])
            # The runner exclusively writes its phase receipt before opening any API client.
            assert not (E/(item['key']+'-phase.json')).exists()
            assert not (old.BASE/item['key']).exists()
            item['not_dispatched'] = True
        if item['kind'] != 'business' and calls is not None:
            assert type(calls) is int and 0 <= calls <= item['reserved']
            item['charged'] = calls
        item.update(state='settled', recovery_review=str(path.resolve()),
                    recovery_review_sha256=sha256(path.read_bytes()).hexdigest())
        old.write(target,ledger)


def repair_bounds(batch, phase, receipt, plan):
    manifest = receipt['repair_manifest']
    _, _, limit = load_repair_suite(manifest)
    assert manifest['candidate_version'] == receipt['candidate_version']
    if phase == 'repair':
        # Historical single-wave receipts are read-only evidence, never new dispatch IDs.
        assert batch in ('seams51','seams52')
        original_plan = read(batch+'-acceptance-plan.json')
        path = E/(batch+'-repair-manifest.json')
        assert sha256(path.read_bytes()).hexdigest() == receipt['repair_manifest_sha256'] == original_plan['repair_manifest_sha256']
        assert old.read(path) == manifest
        assert original_plan['source_version'] == receipt['candidate_version']
    else:
        assert batch == BATCH
        assert receipt['repair_manifest_sha256'] == plan['repair_manifests'][phase.split('-',1)[1]]
    return manifest['case_ids'], limit


def qualification_gate(plan, mode, pool, identity, manifest, release):
    """The Kimi window requires five actual passing judgements before the next five."""
    assert mode == 'repair' and manifest, 'Use the frozen selected-case manifests'
    if pool != 'initial':
        return  # Existing affected-repair authority, impact and shared budget still apply.
    stage = plan['execution']
    if identity == 'qualification':
        assert manifest['case_ids'] == stage['qualification_cases']
        return
    assert identity == 'remaining'
    assert manifest['case_ids'] == stage['remaining_cases_after_qualification_pass']
    receipt = read('seams55-initial-qualification-phase.json')
    assert receipt['candidate_version'] == plan['source_version']
    assert receipt['active_release_id'] == release and receipt['diagnostic_exit_code'] == 0
    assert receipt['temporary_capability_absent'] is True
    assert len(receipt['grants']) == len(receipt['revoked']) == 5
    assert {g['grant_id'] for g in receipt['grants']} == {g['grant_id'] for g in receipt['revoked']}
    assert 5 <= receipt['provider_calls'] <= 10
    assert receipt['repair_manifest_sha256'] == plan['repair_manifests']['qualification']
    assert receipt['repair_manifest']['case_ids'] == stage['qualification_cases']
    folder = old.BASE/'seams55-initial-qualification'
    assert old.read(folder/'run-summary.json')['all_cases_evaluated'] is True
    for case in stage['qualification_cases']:
        assert old.read(folder/(case+'-comparison.json'))['passed'] is True


def results_gate(plan, baseline, *, require_all=False):
    """Use existing case receipts/checkers; retain each case's actual source version."""
    review = read(BATCH+'-results-independent-review.json')
    if BATCH in {'seams54', 'seams55'}:
        # This window explicitly conditions natural business on all ten cases.
        require_all = True
        assert review['all_frozen_expectations_met'] is True
    assert review['approved_by_root'] is True and review['controls_reviewed'] is True
    assert review['candidate_version'] == plan['source_version']
    assert review['active_release_id'] == baseline['active_release_id']
    assert review['diagnostic_only'] is True and review['cannot_release'] is True
    expected = plan['fixed_verification']['case_order'] + plan['heldout_verification']['case_order']
    assert len(review['cases']) == len(expected) == 10
    assert {c['case_id'] for c in review['cases']} == set(expected)
    verdicts = []
    for case in review['cases']:
        phase = case['phase']; key = case['case_id']; batch = case.get('batch', BATCH)
        assert batch in ('seams51','seams52',BATCH)
        selected = re.fullmatch(r'(initial|repair)-[a-z0-9][a-z0-9-]{0,31}', phase)
        historical_repair = phase == 'repair' and batch in ('seams51','seams52')
        assert phase in ('fixed','heldout') or selected or historical_repair
        receipt = read(f'{batch}-{phase}-phase.json')
        folder = old.BASE/f'{batch}-{phase}'
        summary = old.read(folder/'run-summary.json')
        if selected or historical_repair:
            ids, limit = repair_bounds(batch,phase,receipt,plan)
            assert key in ids; count = len(ids)
        else:
            ids = plan['fixed_verification' if phase == 'fixed' else 'heldout_verification']['case_order']
            assert key in ids; count = len(ids); limit = count*2
        assert receipt['diagnostic_exit_code'] == 0 and count <= receipt['provider_calls'] <= limit
        assert receipt['temporary_capability_absent'] and len(receipt['grants']) == len(receipt['revoked']) == count
        assert summary['all_cases_evaluated'] is True and receipt['active_release_id'] == baseline['active_release_id']
        assert case['candidate_version'] == receipt['candidate_version']
        if case['candidate_version'] != plan['source_version']:
            impact = review['source_impact_reviews'][case['candidate_version']]
            impact_check(plan, impact)
            assert impact['impact_by_case'][key] == 'unaffected' and case['reuse_rationale']
        comparison = folder/(key+'-comparison.json')
        assert sha256(comparison.read_bytes()).hexdigest() == case['comparison_sha256']
        result = old.read(comparison); passed = result['passed'] is True
        verdicts.append(passed)
        assert passed or (not require_all and may_continue_case(result.get('category'),result.get('actual',{})))
        assert {key+'.jsonl',key+'-http.json','model-wire.jsonl','run-summary.json'} <= case['evidence_sha256'].keys()
        for name, digest in case['evidence_sha256'].items():
            path = (folder/name).resolve(); assert path.is_relative_to(folder.resolve())
            assert sha256(path.read_bytes()).hexdigest() == digest
    assert review['all_frozen_expectations_met'] is all(verdicts)
    if require_all: assert all(verdicts)


def business_main(arguments):
    parser = argparse.ArgumentParser()
    parser.add_argument('--attempt', required=True)
    parser.add_argument('command', choices=('prepare','request','accept','cleanup','release-check'))
    parser.add_argument('--case', choices=('1','2','3','4'))
    parser.add_argument('--review')
    args = parser.parse_args(arguments)
    assert re.fullmatch(r'[a-z0-9][a-z0-9-]{0,31}', args.attempt)
    window = authority(live=args.command not in {'cleanup','release-check'})
    plan = read(BATCH+'-acceptance-plan.json')
    attempt = plan['business_attempts'][args.attempt]
    assert attempt['candidate_version'] == plan['source_version']
    if args.attempt != 'initial': impact_check(plan, attempt['repair_impact'])
    prefix = 'dsh-comparison-'+BATCH+'-'+args.attempt
    business.BATCH = BATCH; business.PREFIX = prefix; business.DIAGNOSTIC_ONLY = True
    def local_read(name):
        if name == BATCH+'-authorized-window.json': return {**window,'business_requests_limit':4}
        return read(name)
    def config(*, live):
        cfg, current, baseline = CONFIG(live=live)
        cfg.update(acceptance_batch=BATCH, delivery_stream_version='delivery-stream.v2')
        return cfg, current, baseline
    business.read = local_read; business.config = config; business.gate = results_gate
    if args.command == 'release-check':
        _, current, baseline = config(live=False)
        results_gate(current,baseline,require_all=True)
        ledger = read(prefix+'-batch-ledger.json')
        assert ledger['business_started'] == 4 and {i['case'] for i in ledger['requests']} == {'1','2','3','4'}
        for item in ledger['requests']:
            assert item.get('content_accepted') is True
            assert sha256(Path(item['review']).read_bytes()).hexdigest() == item['review_sha256']
            business.accept(item['case'],Path(item['review']),current,baseline)
        print('Evidence gate passed; publication approval and daily-environment acceptance remain required.')
        return
    key = prefix+'-'+str(args.case)
    if args.command == 'request':
        assert args.case
        # Reserve before shared helper can authenticate, query or dispatch.
        reserve(key, 'business', 1, plan, attempt.get('repair_impact'))
    sys.argv = [sys.argv[0],args.command]
    if args.case: sys.argv += ['--case',args.case]
    if args.review: sys.argv += ['--review',args.review]
    try:
        business.main()
    finally:
        if args.command == 'request':
            path = E/(key+'-state.json')
            terminal = path.exists() and old.read(path).get('status') == 'completed'
            settle(key, business_terminal=terminal)


def main():
    global BATCH
    selection = argparse.ArgumentParser(add_help=False)
    selection.add_argument('--batch', choices=('seams53','seams54','seams55'), default='seams53')
    selected, remaining = selection.parse_known_args(sys.argv[1:])
    BATCH = selected.batch
    sys.argv = [sys.argv[0], *remaining]
    if len(sys.argv) < 2 or sys.argv[1] == 'check':
        print('Prepared only: initial 20 + pooled repair 20 supplier calls; 8 business requests; no HTTP.')
        return
    mode = sys.argv[1]
    if mode == 'reconcile':
        assert len(sys.argv) == 3
        return reconcile(Path(sys.argv[2]))
    if mode == 'business': return business_main(sys.argv[2:])
    assert mode in ('fixed','heldout','repair','verify')
    assert '--pool' not in sys.argv, 'Use verify for the initial pool; repair for the repair pool'
    pool = 'initial' if mode == 'verify' else 'repair'
    if mode == 'verify':
        mode='repair'; sys.argv[1]='repair'; sys.argv += ['--pool','initial']
    name = BATCH+'-'+mode
    if mode == 'repair':
        assert '--repair-id' in sys.argv
        identity = sys.argv[sys.argv.index('--repair-id')+1]
        check_repair_id(mode, identity); name = BATCH+'-'+pool+'-'+identity
    from coverage48_authorized import main as execute
    try:
        execute(**{BATCH: True})
    finally:
        path = E/(name+'-phase.json')
        settle(name, receipt=old.read(path) if path.exists() else None)


if __name__ == '__main__': main()
