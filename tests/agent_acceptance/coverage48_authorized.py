"""One isolated fixed or heldout phase. No publication, resume or business requests."""
import argparse
from datetime import datetime, UTC
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from semantic_focus46_execute import JsonOnlyDiagnosticTransport, load_suite, load_repair_suite, validate_tasks
from semantic_focus46_preflight import FIXTURES

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT/'tests/dsh_comparison_runtime'
WS = BASE/'ws'
EVIDENCE = ROOT/'docs/reports/agent-comprehensive-20261102/evidence'
USER = '04819050-e0bc-45d5-9f07-5923dfe5ae4e'
ROLE = '88e6e312-b694-4ec7-a302-3874cca98176'
CAPABILITY = 'network.egress_grant.manage'
GRANTS = '/api/admin/network-policy/egress-grants'
MODEL_ACCESS = '/api/model-access/v1'
DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
CANDIDATE = 'a1a2ac61b3bdcff28dad5f69f026db5a5403edd7d9a98f58e58d765371b1e7ec'
WINDOW = ('2026-11-04T08:40:40Z','2026-11-04T09:38:40Z','2026-11-04T09:40:40Z')


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def checked(response):
    response.raise_for_status()
    return response.json()


def absolute_manifest_path(value):
    # The runner later changes into the isolated workspace before reopening this file.
    return Path(value).resolve(strict=True)


def approved_verifier_binding(snapshot, plan):
    """Read-only proof of the explicitly approved entry, not a model-name guess."""
    expected = plan['configuration_change']
    binding = next(b for b in snapshot['purpose_bindings']
                   if b['purpose_id'] == 'attachment_analysis' and b['network_mode'] == 'connected')
    model = next(m for m in snapshot['models'] if m['model_entry_id'] == binding['model_entry_id'])
    assert binding['model_entry_id'] == plan['approved_verifier_model_entry_id'] == expected['after_model_entry_id']
    assert model['model_id'] == plan['official_api_model'] == expected['model_id']
    assert binding['model_revision'] == model['revision'] == expected['after_model_revision']
    assert model.get('reasoning_effort') == expected['reasoning_effort']
    assert binding['timeout_seconds'] == expected['timeout_seconds']
    assert binding['max_output_tokens'] == expected['max_output_tokens']
    connection = next(c for c in snapshot['connections'] if c['connection_id'] == model['connection_id'])
    assert connection['destination_id'] == plan['purpose_destinations']['attachment_analysis'] == expected['destination_id']
    return binding, model


def main(*, controlled_high=False, seams49=False, seams50=False, seams51=False, seams52=False, seams53=False, seams54=False, seams55=False):
    pooled = seams53 or seams54 or seams55
    seams51 = seams51 or seams52 or pooled
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('fixed','heldout','repair') if seams51 else ('fixed','heldout'))
    parser.add_argument('--repair-manifest', type=absolute_manifest_path)
    if pooled:
        parser.add_argument('--repair-id')
        parser.add_argument('--pool', choices=('initial','repair'), default='repair')
    args = parser.parse_args()
    heldout = args.mode == 'heldout'
    if bool(args.repair_manifest) != (args.mode=='repair'):
        raise ValueError('Only repair mode takes an explicit frozen repair manifest')
    repair = read(args.repair_manifest) if args.repair_manifest else None
    seams50 = seams50 or seams51
    seams49 = seams49 or seams50  # Same unchanged-publication route; a new ledger is mandatory.
    prefix = 'seams55' if seams55 else 'seams54' if seams54 or seams55 else 'seams53' if seams53 else 'seams52' if seams52 else 'seams51' if seams51 else 'seams50' if seams50 else 'seams49' if seams49 else 'controlled-high' if controlled_high else 'coverage48'
    authorized_window = (('2026-11-05T00:51:13Z','2026-11-05T01:41:13Z','2026-11-05T01:51:13Z') if seams49 else
        ('2026-11-04T10:56:44Z','2026-11-04T12:16:44Z','2026-11-04T12:26:44Z') if controlled_high else WINDOW)
    name = prefix+'-'+args.mode
    if pooled:
        from seams53 import check_repair_id
        check_repair_id(args.mode, args.repair_id)
        if args.mode == 'repair': name = prefix+'-'+args.pool+'-'+args.repair_id
        elif args.pool != 'repair': raise ValueError('Only selected-case runs choose a pool')
    run = BASE/name
    receipt = EVIDENCE/(name+'-phase.json')
    window = read(EVIDENCE/(prefix+'-authorized-window.json'))
    if seams50:
        if window.get('status') != 'authorized_new_window' or window.get('authorized') is not True:
            raise RuntimeError('A fresh explicit authorization is required; prepared or closed windows cannot run')
        authorized_window = tuple(window[key] for key in ('approved_at','last_new_task_at','expires_at'))
    if (window['approved_at'],window['last_new_task_at'],window['expires_at']) != authorized_window:
        raise ValueError('Incorrect approval window')
    start, last_new, end = map(datetime.fromisoformat,authorized_window)
    if seams50 and not (start.tzinfo and start < last_new < end
                        and (end-start).total_seconds() <= 5400 and (end-last_new).total_seconds() >= 600):
        raise ValueError('The approved window allows at most 90 minutes with 10 minutes reserved for cleanup')
    grant_until = authorized_window[1 if controlled_high or seams49 else 2]
    reason = window['approval_reference']
    if not reason or len(reason)>256 or window['verification_calls_limit'] != 20:
        raise ValueError('Incorrect approval scope')

    def require_live():
        if seams50 and read(EVIDENCE/(prefix+'-authorized-window.json')).get('status') != 'authorized_new_window':
            raise RuntimeError('The acceptance window is closed')
        if not start <= datetime.now(UTC) < last_new:
            raise RuntimeError('Outside the authorized new-task window')

    require_live()
    publication = read(EVIDENCE/(prefix+'-publication.json'))
    if publication.get('published') is not True or publication.get('status') != (
            'unchanged_published_bindings' if seams49 and not (seams54 or seams55) else 'published_single_attachment_binding'):
        raise RuntimeError('The approved publication did not pass its gate')
    active_state = publication['state']
    release = active_state['active_release_id']
    plan = read(EVIDENCE/(prefix+('-acceptance-plan.json' if controlled_high or seams49 else '-validation-plan.json')))
    if controlled_high or seams49:
        candidate = plan['source_version']
        if read(EVIDENCE/(prefix+'-source-sync.json'))['source_version'] != candidate:
            raise RuntimeError('Candidate version changed')
        source_manifest = plan['source_manifest']
        if seams51 and 'coverage-v3-expected.json' not in plan['frozen_assets']:
            raise ValueError('V3 expectations must be frozen independently in the new plan')
        for asset, digest in plan['frozen_assets'].items():
            if sha256((FIXTURES/asset).read_bytes()).hexdigest()!=digest:
                raise RuntimeError('Frozen fixture changed: '+asset)
    else:
        candidate = CANDIDATE
        manifest = read(EVIDENCE/'coverage48-source-manifest.json')
        if plan['candidate_version'] != candidate or manifest['candidate_version'] != candidate:
            raise RuntimeError('Candidate version changed')
        source_manifest = manifest['files']
    for item in source_manifest:
        path = (WS/item['path']).resolve(strict=True)
        if not path.is_relative_to(WS.resolve()) or sha256(path.read_bytes()).hexdigest() != item['sha256' if controlled_high or seams49 else 'after_sha256']:
            raise RuntimeError('Candidate file changed: '+item['path'])
    for script, digest in plan.get('scripts_sha256',{}).items():
        if sha256((ROOT/'tests/agent_acceptance'/script).read_bytes()).hexdigest() != digest:
            raise RuntimeError('Frozen script changed: '+script)

    fixed, coverage, limit = load_repair_suite(repair) if repair else load_suite(heldout)
    if repair:
        if repair['candidate_version'] != candidate:
            raise ValueError('Repair candidate differs from the loaded source manifest')
        expected_manifest = (plan.get('repair_manifests', {}).get(args.repair_id)
                             if pooled else plan.get('repair_manifest_sha256'))
        if sha256(args.repair_manifest.read_bytes()).hexdigest()!=expected_manifest:
            raise ValueError('Repair manifest is not frozen in the acceptance plan')
        for relative,digest in repair['first_deviation_evidence_sha256'].items():
            evidence_path=(ROOT/relative).resolve(strict=True)
            if not evidence_path.is_relative_to(ROOT) or sha256(evidence_path.read_bytes()).hexdigest()!=digest:
                raise ValueError('Repair evidence changed')
    if seams55:
        from seams53 import qualification_gate
        qualification_gate(plan, args.mode, args.pool, args.repair_id, repair, release)
    coverage_cases = {case['id'] for case in coverage['cases']} if coverage else set()
    order = repair['case_ids'] if repair else list(fixed) if heldout else plan['fixed_verification']['case_order']
    cases = [{'case_id': case, 'kind': 'coverage' if case in coverage_cases else 'entailment'} for case in order]
    validate_tasks(cases, set(order) if repair else set(fixed)|coverage_cases, coverage_cases)
    if not heldout and not repair and (len(cases)!=8 or limit!=16 or any(case not in coverage_cases for case in order[:2])):
        raise RuntimeError('Fixed coverage cases must run before six entailment cases')
    if heldout and not seams51:
        review = read(EVIDENCE/(prefix+'-fixed-independent-review.json'))
        previous = read(EVIDENCE/(prefix+'-fixed-phase.json'))
        if not (len(cases)==2 and limit==4 and review.get('approved_by_root') is True
                and review.get('all_frozen_expectations_met') is True
                and review.get('candidate_version')==candidate and review.get('active_release_id')==release
                and review.get('case_ids')==plan['fixed_verification']['case_order']
                and previous['diagnostic_exit_code']==0 and 0<=previous['provider_calls']<=16
                and previous['temporary_capability_absent'] and len(previous['grants'])==len(previous['revoked'])==8):
            raise RuntimeError('Heldout requires independent acceptance and cleanup of all eight fixed cases')
        if (controlled_high or seams49) and any(not read(BASE/(prefix+'-fixed')/(case+'-comparison.json'))['passed']
                                   for case in plan['fixed_verification']['case_order']):
            raise RuntimeError('Fixed phase contains a stopped or mismatched comparison')
        if (controlled_high or seams49) and (previous['candidate_version']!=candidate or previous['active_release_id']!=release
                                or previous['provider_calls']<8):
            raise RuntimeError('Fixed phase proof does not match the current source and publication')
    if heldout and seams51:
        previous = read(EVIDENCE/(prefix+'-fixed-phase.json'))
        summary = read(BASE/(prefix+'-fixed')/'run-summary.json')
        if not (previous['diagnostic_exit_code']==0 and 8 <= previous['provider_calls'] <= 16
                and previous['candidate_version']==candidate and previous['active_release_id']==release
                and previous['temporary_capability_absent'] and len(previous['grants'])==len(previous['revoked'])==8
                and summary.get('all_cases_evaluated') is True):
            raise RuntimeError('Independent heldout requires completed fixed cases, identical version/release and cleanup')
    if seams51 and window.get('repair_verification_calls_limit') != 20:
        raise ValueError('Repair calls must be reserved separately, never borrowed by the initial cases')
    if run.exists() or receipt.exists():
        raise FileExistsError('No restart or resume of a phase')

    paths = {Path(item['path']).name: item for item in plan['documents']}
    source_keys = {'synthetic_inspection.docx'} if heldout else {'synthetic_inspection.docx','视频总结.docx'}
    documents = {}
    for key in source_keys:
        path = (ROOT/paths[key]['path']).resolve(strict=True)
        data = path.read_bytes()
        digest = sha256(data).hexdigest()
        if digest != paths[key]['sha256']:
            raise RuntimeError('Original bytes changed')
        documents[key] = (data,digest)

    if pooled:
        import seams53 as driver
        driver.BATCH = prefix
        driver.reserve(name, args.pool if repair else 'initial', limit, plan, repair)

    os.chdir(WS)
    from dotenv import dotenv_values, load_dotenv
    load_dotenv(WS/'.env',override=True)
    os.environ.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
    sys.path.insert(0,str(ROOT/'tests/agent_comprehensive_runtime/python-packages'))
    sys.path.insert(0,str(WS/'apps/api'))
    from app.core.config import get_settings
    if get_settings().database_url != 'sqlite:///'+(WS/'data/app.db').as_posix():
        raise RuntimeError('Only the isolated database is allowed')
    from fastapi.testclient import TestClient
    from app.infrastructure.governed_http import GovernedHttpClient
    from app.main import app

    options = {'base_url':'http://127.0.0.1:5128','headers':{'Origin':'http://127.0.0.1:5198'}}
    env = dotenv_values(WS/'.env')
    employee_credentials = read(ROOT/'tests/ca27/credentials.json')
    admin_credentials = {'username':env['SMOKE_USERNAME'],'password':env['SMOKE_PASSWORD']}
    proof = {'mode':args.mode,'approval_reference':reason,'expires_at':authorized_window[-1],
             'candidate_version':candidate,'active_release_id':release,
             'documents':[],'grants':[],'revoked':[],'manager_active':False,
             'provider_calls':0,'supplier_limit':limit, 'repair_manifest':repair,
             'repair_manifest_sha256':sha256(args.repair_manifest.read_bytes()).hexdigest() if repair else None}
    with receipt.open('x',encoding='utf-8') as stream:
        json.dump(proof,stream,ensure_ascii=False,indent=2)

    def save():
        temporary = receipt.with_suffix('.tmp')
        temporary.write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        temporary.replace(receipt)

    def login(employee,admin):
        checked(employee.post('/api/auth/login',json=employee_credentials))
        checked(admin.post('/api/auth/login',json=admin_credentials))
        if checked(employee.get('/api/auth/me'))['user_id'] != USER:
            raise RuntimeError('Unexpected test employee')

    def capabilities(admin):
        return checked(admin.get(f'/api/admin/users/{USER}/roles'))['capabilities']

    def require_publication(admin):
        from app.domain.model_access.contracts import ModelAccessStateV1
        if ModelAccessStateV1.model_validate(checked(admin.get(MODEL_ACCESS+'/state'))) != ModelAccessStateV1.model_validate(active_state):
            raise RuntimeError('Published model state drifted')
        snapshot = checked(admin.get(MODEL_ACCESS+'/releases/'+release))
        binding = next(item for item in snapshot['purpose_bindings'] if item['purpose_id']=='attachment_analysis')
        model = next(item for item in snapshot['models'] if item['model_entry_id']==binding['model_entry_id'])
        expected_model = plan['official_api_model'] if seams54 or seams55 else 'deepseek-v4-pro' if seams49 else plan['configuration_change']['new_model_entry_write']['model_id'] if controlled_high else plan['official_api_model'].split()[0]
        if model['model_id'] != expected_model:
            raise RuntimeError('Active attachment verification model differs from the approved model')
        if seams54 or seams55:
            approved_verifier_binding(snapshot, plan)
        if seams49:
            actual = []
            for purpose in ('answer', 'attachment_analysis'):
                bound = next(b for b in snapshot['purpose_bindings'] if b['purpose_id']==purpose and b['network_mode']=='connected')
                entry = next(m for m in snapshot['models'] if m['model_entry_id']==bound['model_entry_id'])
                actual.append({k:bound[k] for k in ('purpose_id','network_mode','timeout_seconds','max_output_tokens')} |
                              {k:entry.get(k) for k in ('model_id','reasoning_effort')})
            if actual != read(EVIDENCE/(prefix+'-active-bindings.json'))['bindings']:
                raise RuntimeError('Published answer/verification bindings changed')
        if controlled_high and (model.get('reasoning_effort')!='high'
                or model['connection_id']!=plan['configuration_change']['connection_id']
                or any(item['model_entry_id']==model['model_entry_id'] and item['purpose_id']!='attachment_analysis'
                       for item in snapshot['purpose_bindings'])):
            raise RuntimeError('Published high entry is not isolated to attachment verification')

    def manager(admin, enable):
        role = next(item for item in checked(admin.get('/api/admin/roles'))['items'] if item['id']==ROLE)
        items = checked(admin.get(f'/api/admin/roles/{ROLE}/capabilities'))['capabilities']
        if [item['key'] for item in items] != [CAPABILITY]:
            raise RuntimeError('Unexpected temporary role scope')
        body = {'expected_role_version':role['version'],'reason':reason}
        if enable:
            if datetime.now(UTC)>=end:
                raise RuntimeError('Temporary manager may not be restored after expiry')
            checked(admin.post(f'/api/admin/users/{USER}/roles',json={**body,'role_id':ROLE,'valid_until':authorized_window[-1]}))
        else:
            checked(admin.request('DELETE',f'/api/admin/users/{USER}/roles/{ROLE}',json=body))
        proof['manager_active'] = enable
        save()

    with TemporaryDirectory(prefix=name+'-') as private:
        private = Path(private)
        headers_path, request_path = private/'headers.json', private/'requests.json'
        try:
            with JsonOnlyDiagnosticTransport(GovernedHttpClient,limit=0), TestClient(app,**options) as employee, TestClient(app,**options) as admin:
                login(employee,admin)
                require_publication(admin)
                if CAPABILITY in capabilities(admin):
                    raise RuntimeError('Temporary management permission must be absent before setup')
                availability = checked(employee.get(MODEL_ACCESS+'/availability'))
                tasks = []
                for case in cases:
                    require_live()
                    key = '视频总结.docx' if case['case_id']=='R46_actual_added_future' else 'synthetic_inspection.docx'
                    data, digest = documents[key]
                    session = checked(employee.post('/api/sessions',json={'session_type':'dialogue',
                        'title':'固定核验 '+case['case_id'],
                        'network_preference':{'contract_version':'network-policy.v1','answer_method':'cloud',
                                              'expected_availability_revision':availability['availability_revision']}}))
                    uploaded = checked(employee.post('/api/chat/attachments',data={'session_id':session['session_id']},
                                                    files={'file':(key,data,DOCX)}))
                    ref = uploaded['attachment_ref']
                    proof['documents'].append({'case_id':case['case_id'],'session_id':session['session_id'],
                                               'attachment_ref':ref,'sha256':digest})
                    save()
                    query = coverage['request'] if case['kind']=='coverage' else '请分析上传文件，概述登记内容。'
                    tasks.append({**case,'request':{'message':query,'session_id':session['session_id'],'history':[],
                        'stream':False,'client_correlation_id':str(uuid4()),'expected_session_revision':session['message_revision'],
                        'workspace_mode':'auto','delivery_preference':'answer','network_contract_version':'network-policy.v1',
                        'answer_method':'cloud','expected_network_binding_revision':session['network_binding']['revision'],
                        'attachment_refs':[ref],'attachment_analysis_refresh':True}})
                require_live()
                manager(admin,True)
                try:
                    recipient = next(item for item in checked(employee.get(GRANTS+'/recipients'))['items']
                                     if item['destination_id']==(plan['purpose_destinations']['attachment_analysis']
                                                               if seams54 or seams55 else 'deepseek-official'))
                    for doc in proof['documents']:
                        require_live()
                        source_id = 'original:'+doc['attachment_ref']
                        source = checked(employee.get(GRANTS+'/source',params={'source_kind':'attachment','source_id':source_id}))['source']
                        if source['source_id']!=source_id or source['content_hash']!=doc['sha256']:
                            raise RuntimeError('Uploaded original identity changed')
                        grant = checked(employee.post(GRANTS,json={'source_kind':'attachment','source_id':source_id,
                            'source_version':source['version'],'content_hash':source['content_hash'],
                            'destination_id':recipient['destination_id'],'destination_revision':recipient['destination_revision'],
                            'purpose':'attachment_analysis','reason':reason,'expires_at':grant_until}))
                        proof['grants'].append(grant)
                        save()
                finally:
                    manager(admin,False)
                require_publication(admin)
                headers_path.write_text(json.dumps({'Origin':options['headers']['Origin'],'Cookie':'; '.join(
                    f'{key}={value}' for key,value in employee.cookies.items())}),encoding='utf-8')
                request_path.write_text(json.dumps(tasks,ensure_ascii=False),encoding='utf-8')
            require_live()
            proof['provider_calls'] = None
            save()
            command = [str(ROOT/'apps/api/.venv/Scripts/python.exe'),
                       str(ROOT/'tests/agent_acceptance/semantic_focus46_execute.py'),
                       '--execute','--headers',str(headers_path),'--requests',str(request_path),'--output',str(run)]
            if heldout:
                command.append('--heldout')
            if repair:
                repair_path = private/'repair.json'
                repair_path.write_text(json.dumps(repair),encoding='utf-8')
                command.extend(['--repair-manifest',str(repair_path)])
            if controlled_high or seams49:
                command.append('--controlled-high')
            if seams51:
                command.extend(['--coverage-v3','--independent-cases'])
            child = subprocess.run(command,cwd=ROOT,timeout=(last_new-datetime.now(UTC)).total_seconds())
            proof['diagnostic_exit_code'] = child.returncode
            if child.returncode:
                raise RuntimeError('Diagnostic failed; no continuation or retry')
            calls = read(run/'run-summary.json')['provider_calls']
            if type(calls) is not int or not 0 < calls <= limit:
                raise RuntimeError('Unexpected diagnostic provider call count')
        except BaseException as exc:
            proof['failure_class'] = type(exc).__name__
            raise
        finally:
            headers_path.unlink(missing_ok=True)
            summary = run/'run-summary.json'
            if summary.exists():
                try:
                    proof['provider_calls'] = read(summary)['provider_calls']
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    proof['summary_error_class'] = type(exc).__name__
            try:
                with JsonOnlyDiagnosticTransport(GovernedHttpClient,limit=0), TestClient(app,**options) as employee, TestClient(app,**options) as admin:
                    login(employee,admin)
                    if proof['grants'] and not proof['manager_active']:
                        if CAPABILITY in capabilities(admin):
                            raise RuntimeError('Unexpected management permission appeared during the phase')
                        manager(admin,True)
                    try:
                        failures = []
                        for grant in proof['grants']:
                            try:
                                result = checked(employee.patch(GRANTS+'/'+grant['grant_id'],
                                    json={'expected_revision':grant['revision'],'status':'REVOKED'}))
                                if result['status'] != 'REVOKED':
                                    raise RuntimeError('Revocation not confirmed')
                                proof['revoked'].append({'grant_id':result['grant_id'],'status':result['status']})
                                save()
                            except Exception as exc:
                                failures.append({'grant_id':grant['grant_id'],'error_class':type(exc).__name__})
                        if failures:
                            proof['revocation_failures'] = failures
                            raise RuntimeError('Some grant revocations did not complete')
                    finally:
                        if proof['manager_active']:
                            manager(admin,False)
                        proof['temporary_capability_absent'] = CAPABILITY not in capabilities(admin)
            except Exception as exc:
                proof['cleanup_error_class'] = type(exc).__name__
                if 'failure_class' not in proof:
                    raise
            finally:
                proof['ended_at'] = datetime.now(UTC).isoformat()
                save()
    print(json.dumps({'phase':args.mode,'provider_calls':proof['provider_calls'],
                      'revoked':len(proof['revoked']),'temporary_capability_absent':proof['temporary_capability_absent']}))


if __name__ == '__main__':
    main()
