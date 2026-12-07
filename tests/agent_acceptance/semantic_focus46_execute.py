"""Opt-in isolated ASGI acceptance runner, never starts a listening service.

Default execution performs no app import or outbound call. --execute requires normal
authenticated headers and eight prepared normal ChatRequest payloads; it neither
logs in nor uploads/grants/publishes. Only tests-only Analysis seam is replaced.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from threading import Lock
from contextvars import ContextVar

from semantic_focus46_preflight import FIXTURES, load_heldout_inputs, load_inputs


class JsonOnlyDiagnosticTransport:
    """Deny every non-JSON entry and direct chunks; preserve real JSON internals."""
    def __init__(self, client_class, *, limit=16):
        self.client_class=client_class
        self.limit=limit
        self.calls=0
        self.lock=Lock()
        self.inside_json=ContextVar('focus46_inside_json',default=False)

    def __enter__(self):
        from semantic_focus46_runner import DIAGNOSTIC_CALL
        cls=self.client_class
        self.originals={name:getattr(cls,name) for name in dir(cls)
                        if callable(getattr(cls,name)) and
                        (name.startswith(('request_', 'stream_')) or name=='_request_chunks')}
        if not {'request_json','request_bytes','stream_json','_request_chunks'}<=self.originals.keys():
            raise RuntimeError('Unexpected governed transport contract')
        owner=self
        def deny(*args,**kwargs):
            raise RuntimeError('Diagnostic permits JSON verification transport only')
        def json_only(client,*args,**kwargs):
            if DIAGNOSTIC_CALL.get() not in {'verification_reduce','verification_repair'}:
                raise RuntimeError('Diagnostic forbids non-verification model calls')
            with owner.lock:
                if owner.calls>=owner.limit:raise RuntimeError('Diagnostic provider call ceiling reached')
                owner.calls+=1
            token=owner.inside_json.set(True)
            try:return owner.originals['request_json'](client,*args,**kwargs)
            finally:owner.inside_json.reset(token)
        def chunks(client,*args,**kwargs):
            if not owner.inside_json.get():raise RuntimeError('Direct diagnostic byte transport denied')
            yield from owner.originals['_request_chunks'](client,*args,**kwargs)
        for name in self.originals:setattr(cls,name,deny)
        cls.request_json=json_only
        cls._request_chunks=chunks
        return self

    def __exit__(self,*args):
        for name,original in self.originals.items():setattr(self.client_class,name,original)


def record_http_attempt(output, task):
    """Durable before local HTTP dispatch, even if Analysis is never reached."""
    payload=json.dumps(task['request'],ensure_ascii=False,sort_keys=True,separators=(',',':'))
    with (output/(task['case_id']+'-attempt.json')).open('x',encoding='utf-8') as stream:
        json.dump({'status':'http_attempt_started','case_id':task['case_id'],'kind':task['kind'],
                   'request_sha256':hashlib.sha256(payload.encode()).hexdigest()},stream)
        stream.flush()
        os.fsync(stream.fileno())


def load_coverage():
    raw=(FIXTURES/'coverage-inputs.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!='7f5fbfaadd65c98063b83495d278ba0e5ac7be9c1f298fa9bebc664cff79e80a':
        raise ValueError('Frozen coverage inputs changed')
    return json.loads(raw)


def fixed_attachment_understanding(query):
    """Untrusted diagnostic task type; normal Routing still validates and authorizes it."""
    from app.domain.agent_run.understanding import parse_understanding_candidate_v2
    return parse_understanding_candidate_v2(json.dumps({
        'workspace_candidate':'knowledge','task_candidate':'attachment_diagnostic',
        'desired_output':'answer','deliverable_spec':{'response_mode':'answer_only'},'confidence':1.0,
        'goal_candidates':[{'candidate_id':'diagnostic','ordinal':1,
            'goal_type':'knowledge.attachment_full_text_analysis','objective':'Analyze the selected attachment',
            'standalone_query':query,'requirement_span':{'start':0,'end':len(query)},
            'output_intent':'summary','confidence':1.0}]}), effective_query=query)


def require_coverage_decision(result):
    if result.failure_code is not None:
        raise RuntimeError('Coverage protocol failed; stop this batch: '+result.failure_code)


def load_suite(heldout):
    inputs = load_heldout_inputs() if heldout else load_inputs()
    return {case['case_id']: case for case in inputs}, (None if heldout else load_coverage()), (4 if heldout else 16)


def load_repair_suite(manifest):
    fixed, coverage, _ = load_suite(False)
    heldout, _, _ = load_suite(True)
    fixed.update(heldout)
    known = set(fixed) | {case['id'] for case in coverage['cases']}
    selected = manifest.get('case_ids', [])
    initial_selection = (manifest.get('acceptance_batch') == 'seams55'
                         and manifest.get('validation_kind') == 'initial_configuration_qualification')
    if (not selected or len(selected)>10 or len(set(selected))!=len(selected) or not set(selected)<=known
            or (manifest.get('supplier_call_limit') != 2*len(selected)
                if manifest.get('acceptance_batch') in {'seams53','seams54','seams55'} else manifest.get('supplier_call_limit') != 20)
            or not manifest.get('candidate_version')
            or (not initial_selection and (not manifest.get('changed_source_paths')
                or not manifest.get('first_deviation_evidence_sha256')))
            or set(manifest.get('impact_by_case',{})) != known):
        raise ValueError('Repair needs a bounded affected-case list and complete source-impact evidence')
    if {key for key,value in manifest['impact_by_case'].items() if value=='affected'} != set(selected):
        raise ValueError('Repair case list must exactly match the declared affected cases')
    allowed = {'affected','unaffected'}
    if manifest.get('acceptance_batch') == 'seams55':
        allowed.add('deferred')  # Not selected in this stage; never evidence of source-independence.
    if any(value not in allowed for value in manifest['impact_by_case'].values()):
        raise ValueError('Every previous case must have an explicit impact decision')
    return fixed, coverage, manifest['supplier_call_limit']


def validate_tasks(tasks, all_ids, coverage_cases):
    if not isinstance(tasks,list) or len(tasks)!=len(all_ids) or {t['case_id'] for t in tasks}!=all_ids:
        raise ValueError('Require all fixed cases for the selected mode exactly once')
    if any(t['kind']!=('coverage' if t['case_id'] in coverage_cases else 'entailment') for t in tasks):
        raise ValueError('Case kind must match its frozen task')


# Only these evaluated case failures are independent. Unknown/control failures stop.
INDEPENDENT_PROTOCOL_CODES = frozenset({
    'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID',
    'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INCOMPLETE',
    'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_EMPTY',
})


def may_continue_case(category, actual):
    if category in {'coverage_failure', 'semantic_misjudgment'}:
        return True
    code=actual.get('failure_code')
    if category in {'coverage_protocol_failure', 'verification_protocol_failure'}:
        return code in INDEPENDENT_PROTOCOL_CODES
    if category != 'provider_technical_failure':
        return False
    if code=='ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT':
        return True
    if code not in {'ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED',
                    'ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_UNAVAILABLE'}:
        return False
    failure=actual.get('provider_failure') or {}
    status=failure.get('http_status')
    if status in {401,403,429} or failure.get('reason') in {
            'authentication_or_permission','rate_limit_or_quota','parameter_or_token_limit','redirect_rejected'}:
        return False
    if isinstance(status,int) and 500<=status<600:
        return True
    if status in {400,422} and failure.get('reason') in {'json_instruction_required','unsupported_parameter'}:
        return True
    return (not failure and code=='ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED'
            and actual.get('provider_response_received') is True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--heldout', action='store_true', help='Select only the two frozen synthetic heldout tasks')
    parser.add_argument('--controlled-high', action='store_true', help='Stop on the first host-side frozen expectation mismatch')
    parser.add_argument('--coverage-v3', action='store_true', help='Versioned dual-axis coverage expectations')
    parser.add_argument('--independent-cases', action='store_true', help='Continue evaluated independent content/protocol failures; never control failures')
    parser.add_argument('--repair-manifest', type=Path)
    parser.add_argument('--requests', type=Path)
    parser.add_argument('--headers', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.independent_cases and not (args.coverage_v3 and args.controlled_high):
        parser.error('Independent cases require the explicit v3 checked driver')
    if args.repair_manifest and not args.independent_cases:
        parser.error('Repair is only available in the explicit independent v3 route')
    repair = json.loads(args.repair_manifest.read_text(encoding='utf-8')) if args.repair_manifest else None
    fixed, coverage, provider_limit = load_repair_suite(repair) if repair else load_suite(args.heldout)
    synthetic_manifest = json.loads((FIXTURES/'source-file-manifest.json').read_text(encoding='utf-8'))
    synthetic_path = FIXTURES/'synthetic_inspection.docx'
    if hashlib.sha256(synthetic_path.read_bytes()).hexdigest() != synthetic_manifest['sha256']:
        raise ValueError('Frozen synthetic document bytes changed')
    original_sha256 = (None if args.heldout else
        json.loads((FIXTURES/'real46-source.json').read_text(encoding='utf-8'))['original_document']['sha256'])
    coverage_cases={case['id']:case for case in coverage['cases']} if coverage else {}
    all_ids=set(repair['case_ids']) if repair else set(fixed)|set(coverage_cases)
    if not args.execute:
        print(json.dumps({'status':'offline_ready', 'cases':list(fixed)+list(coverage_cases), 'new_model_calls':0}))
        return
    if not all((args.requests, args.headers, args.output)):
        parser.error('--execute requires --requests, --headers and a new --output directory')
    tasks = json.loads(args.requests.read_text(encoding='utf-8'))
    validate_tasks(tasks, all_ids, coverage_cases)
    headers = json.loads(args.headers.read_text(encoding='utf-8'))
    if not isinstance(headers,dict) or not any(k.lower() in {'cookie','authorization'} for k in headers):
        raise ValueError('Supply normal authenticated session headers; never a provider API key')
    output = args.output.resolve()
    if output.exists():
        # The only continuation is a proven pre-verifier host failure, archived by the driver.
        assert all(p.is_dir() and p.name.startswith('pre-verifier-host-failure') for p in output.iterdir())
        for archive in output.iterdir():
            assert json.loads((archive/'run-summary.json').read_text())['provider_calls']==0
    else:
        output.mkdir(parents=True,exist_ok=False)
    root = Path(__file__).resolve().parents[2]
    ws = root/'tests/dsh_comparison_runtime/ws'
    os.chdir(ws)
    from dotenv import load_dotenv
    load_dotenv(ws/'.env',override=True)
    os.environ.update(LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false')
    sys.path.insert(0,str(root/'tests/agent_comprehensive_runtime/python-packages'))
    sys.path.insert(0,str(ws/'apps/api'))
    from app.core.config import get_settings
    settings = get_settings()
    if settings.database_url!='sqlite:///'+(ws/'data/app.db').as_posix():
        raise RuntimeError('Only the isolated acceptance database is allowed')
    from fastapi.testclient import TestClient
    from app.api import chat_model_runtime
    from app.application.analysis.attachment_full_text_analysis import AttachmentFullTextAnalysisCoordinator, _validate_attachment_request
    from app.application.analysis.attachment_semantic_entailment_verifier import AttachmentSemanticEntailmentVerifier
    from app.domain.agent_run.analysis_candidates import CandidateClaimV1
    from app.domain.agent_run.claims import ClaimScopeV2
    from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
    from app.infrastructure.governed_http import GovernedHttpClient
    from semantic_focus46_runner import DIAGNOSTIC_CALL, run_case, run_verifier_task
    from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
    from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
    from app.domain.agent_run.understanding import SemanticUnderstanding
    from dsh_comparison_transport import install
    install(output)
    original_prepare = chat_model_runtime.prepare_chat_models
    original_analyze = AttachmentFullTextAnalysisCoordinator.analyze
    original_understand = SemanticUnderstanding.understand
    runtimes = {}
    active = {}
    transport=JsonOnlyDiagnosticTransport(GovernedHttpClient,limit=provider_limit)
    publication = []

    def prepare(*a,**kw):
        runtime,sources = original_prepare(*a,**kw)
        identity=(runtime.context.actor_id,runtime.context.model_access_release_id,runtime.context.answer_method)
        if publication and publication[0]!=identity:
            raise RuntimeError('Actor or effective published model configuration changed across diagnostic cases')
        if not publication:publication.append(identity)
        runtimes[runtime.context.request_id]=(runtime,sources)
        return runtime,sources

    class DiagnosticFinished(RuntimeError):pass

    def understand(self,packet,*,attachment_context=False,semantic_goals=None):
        assert attachment_context and semantic_goals is None and not packet.selected_turns
        assert packet.effective_query==active['query']
        return fixed_attachment_understanding(packet.effective_query)

    def analyze(self,request,*,produced_at,strategy=None):
        if active.get('entered'):raise RuntimeError('One Analysis task per fixed case')
        active['entered']=True
        _validate_attachment_request(request)
        if produced_at.tzinfo is None or produced_at.utcoffset() is None:
            raise ValueError('Analysis handoff timestamp must be timezone-aware')
        if produced_at<request.handoff_at or produced_at>=request.evidence.scope_grant_ref.expires_at:
            raise RuntimeError('Normal Evidence handoff is stale')
        handoff=self._handoff_service.prepare(request)
        if handoff.analysis_input is None:raise RuntimeError('Normal Analysis admission failed')
        data=handoff.analysis_input
        is_coverage=active['case_id'] in coverage_cases
        case=(fixed['S01_legal_paraphrase'] if is_coverage else fixed[active['case_id']])
        matches=[item for item in data.evidence.items
                 if getattr(item.candidate.content,'text',None)==case['source_text']]
        if len(matches)!=1:raise RuntimeError('Frozen paragraph is not uniquely present in actual admitted Evidence')
        item=matches[0];candidate=item.candidate
        runtime,sources=runtimes[data.request_ref.request_id]
        expected_sha256 = (original_sha256 if active['case_id']=='R46_actual_added_future'
                           else synthetic_manifest['sha256'])
        original_source=sources.sources.original_attachment_source(actor_id=runtime.context.actor_id,
            session_id=runtime.context.conversation_session_id,attachment_ref=candidate.content.attachment_ref)
        if original_source.content_hash != expected_sha256:
            raise RuntimeError('Admitted document is not the authorized original byte version')
        if is_coverage:
            if data.directive.resolved_query!=coverage['request']:
                raise ValueError('Coverage request differs from frozen input')
            documents=coverage['common_documents']+coverage_cases[active['case_id']]['additional_documents']
            draft=AttachmentAnalysisDraftV1.model_validate({'claims':[
                {'statement_kind':'recommendation' if doc['slot']=='recommendation' else 'fact',
                 'source_refs':[candidate.content.attachment_ref],
                 'source_chunk_ids':[candidate.content.chunk_id],'document':doc} for doc in documents]})
            candidates=AttachmentDraftStrategy(draft).propose(data)
            coverage_result=run_verifier_task(active['case_id'],runtime=runtime,sources=sources,evidence=data.evidence,
                output_directory=output,metadata={'task_kind':'coverage','truth_verification_performed':False},
                invoke=lambda verifier,timeout_ms:verifier.review_request_coverage(data,candidates,timeout_ms=timeout_ms))
            if not args.independent_cases:
                require_coverage_decision(coverage_result)
            active['completed']=True
            raise DiagnosticFinished('Fixed coverage diagnostic completed; no business answer generated')
        text=case['candidate_content']
        if isinstance(text,dict):text=AttachmentDocumentContentV2.model_validate(text).claim_text
        claim=CandidateClaimV1(claim_id='diagnostic-'+case['case_id'],statement_kind=case['statement_kind'],
            text=text,verification_mode='semantic_entailment',evidence_ids=(item.evidence_id,),
            scope=ClaimScopeV2(subject_refs=candidate.subject_refs,entity_refs=candidate.entity_refs,
                period_start=candidate.temporal_scope.period_start,period_end=candidate.temporal_scope.period_end,
                data_as_of=candidate.freshness.data_as_of))
        run_case(case['case_id'],runtime=runtime,sources=sources,claim=claim,evidence=data.evidence,
                 output_directory=output,heldout=args.heldout or active['case_id'].startswith('H'))
        active['completed']=True
        # Diagnostic terminates instead of fabricating a successful business answer.
        raise DiagnosticFinished('Fixed diagnostic completed; no business answer generated')

    chat_model_runtime.prepare_chat_models=prepare
    def traced_analyze(*args,**kwargs):
        try:return analyze(*args,**kwargs)
        except DiagnosticFinished:raise
        except Exception as exc:
            import traceback
            (output/(active['case_id']+'-host-error.json')).write_text(json.dumps({
                'exception_type':type(exc).__name__,'message':str(exc),
                'stack':[{'function':f.name,'line':f.lineno} for f in traceback.extract_tb(exc.__traceback__)]},
                ensure_ascii=False,indent=2),encoding='utf-8')
            raise
    AttachmentFullTextAnalysisCoordinator.analyze=traced_analyze
    SemanticUnderstanding.understand=understand
    transport.__enter__()
    comparisons = []
    try:
        from app.main import app
        with TestClient(app,raise_server_exceptions=False) as client:
            for task in tasks:
                active.clear();active.update(case_id=task['case_id'],query=task['request']['message'])
                payload=task['request']
                if task['kind']=='coverage' and payload.get('message')!=coverage['request']:
                    raise ValueError('Coverage ChatRequest message must equal frozen request')
                if not payload.get('attachment_refs') or payload.get('history') or payload.get('skill_selection'):
                    raise ValueError('Require ordinary attachment ChatRequest with server-owned history')
                # Exact normal path; no private route or authentication dependency overrides.
                record_http_attempt(output,task)
                response=client.post('/api/chat',json=payload,headers=headers)
                (output/(task['case_id']+'-http.json')).write_text(json.dumps({
                    'status_code':response.status_code,'diagnostic_completed':bool(active.get('completed')),
                    'response_body':response.text if not active.get('completed') else None,
                    'provider_calls_total':transport.calls},indent=2),encoding='utf-8')
                if not active.get('completed'):
                    if args.controlled_high:
                        category = 'access_or_provider_call_failure'
                        ledger = output/(task['case_id']+'.jsonl')
                        if task['kind']=='coverage' and ledger.exists():
                            finished = json.loads(ledger.read_text(encoding='utf-8').splitlines()[-1])
                            code = finished.get('decision',{}).get('failure_code')
                            if code in {'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID',
                                        'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INCOMPLETE',
                                        'ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED'}:
                                category = 'coverage_protocol_failure'
                        with (output/(task['case_id']+'-comparison.json')).open('x',encoding='utf-8') as stream:
                            json.dump({'passed':False,'category':category,
                                       'actual':{'http_status':response.status_code,'diagnostic_completed':False}},stream)
                    raise RuntimeError('Stopped: normal request did not finish the fixed diagnostic; do not retry automatically')
                if args.controlled_high:
                    from controlled_high_case_check import check_case
                    try:
                        passed, category, expected, actual = check_case(output,task['case_id'], coverage_v3=args.coverage_v3)
                    except (OSError, ValueError, KeyError, TypeError, StopIteration) as exc:
                        passed, category = False, 'access_or_provider_call_failure'
                        expected, actual = 'verifiable diagnostic evidence', {'error_class':type(exc).__name__}
                    with (output/(task['case_id']+'-comparison.json')).open('x',encoding='utf-8') as stream:
                        json.dump({'passed':passed,'category':category,'expected':expected,'actual':actual},
                                  stream,ensure_ascii=False,indent=2)
                    comparisons.append({'case_id':task['case_id'], 'passed':passed, 'category':category})
                    if not passed and not (args.independent_cases and may_continue_case(category, actual)):
                        raise RuntimeError('Stopped on control failure or legacy first mismatch; do not retry')
    finally:
        chat_model_runtime.prepare_chat_models=original_prepare
        AttachmentFullTextAnalysisCoordinator.analyze=original_analyze
        SemanticUnderstanding.understand=original_understand
        transport.__exit__()
        modules={name:hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
                 for name,module in sys.modules.items() if name.startswith('app.')
                 and getattr(module,'__file__',None) and Path(module.__file__).is_file()}
        (output/'run-summary.json').write_text(json.dumps({'provider_calls':transport.calls,'module_sha256':modules,
            'expected_sent_to_model':False,'business_acceptance':False,
            'case_results':comparisons,'all_cases_evaluated':len(comparisons)==len(tasks),
            'all_expectations_met':len(comparisons)==len(tasks) and all(c['passed'] for c in comparisons),
            'upstream_task_type':'fixed_untrusted_attachment_candidate_normal_route_validation'},indent=2),encoding='utf-8')


if __name__=='__main__':main()
