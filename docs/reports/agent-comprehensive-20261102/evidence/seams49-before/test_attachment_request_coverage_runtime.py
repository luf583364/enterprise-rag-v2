"""Actual request/Evidence/Analysis/recovery/Delivery seams; model verdicts are scripted."""
import hashlib
import json
from datetime import timedelta
from types import SimpleNamespace as NS

import pytest

from app.application.analysis_handoff_service import AnalysisHandoffServiceV2
from app.application.attachment_draft_review import attachment_draft_review
from app.application.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.attachment_full_text_analysis import AttachmentFullTextAnalysisCoordinator
from app.application.attachment_full_text_delivery import AttachmentFullTextDeliveryCoordinator
from app.application.attachment_semantic_entailment_verifier import BatchAttachmentSemanticEntailmentVerifier
from app.application.attachment_verification_alignment import minimum_response
from app.application.claim_verifier_v2 import ClaimVerifierV2
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.domain.agent_run.attachment_request_coverage import request_coverage_units
from app.domain.network_policy.errors import EgressPolicyDenied
from app.tests.test_attachment_execution_evidence_contract import _payload
from app.tests.test_attachment_full_text_analysis import _request, NOW

REF = 'att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
SOURCE = '记录要求检查阀门。记录未记载本期检查结果。'
UNKNOWN = '按已读记录无法确认本期是否检查，需要补充本期检查记录。'
ADVICE = '建议核对本期检查记录。'


def handoff(query='说明当前执行状态；列出待确认资料；给出后续建议。'):
    payload = _payload()
    excerpt = payload.excerpts[0].model_copy(update={
        'text':SOURCE, 'char_end':len(SOURCE), 'content_hash':hashlib.sha256(SOURCE.encode()).hexdigest()})
    base = _request(payload=payload.model_copy(update={'excerpts':(excerpt,)}))
    directive = base.directive.model_copy(update={'resolved_query':query})
    return AnalysisHandoffRequestV2.create(**{**base.model_dump(exclude={'schema_version','content_hash'}),
        'directive':directive, 'directive_decision':base.directive_decision.model_copy(
            update={'directive_ref':directive.to_ref()})})


def draft(*, unknown=False, advice=False):
    docs = [{'slot':'conclusion','body':'资料描述检查安排。'},
            {'slot':'overview','body':'资料包括检查要求。'},
            {'slot':'finding','title':'检查要求','body':'记录要求检查阀门。'}]
    if unknown:
        docs.append({'slot':'finding','title':'待确认','body':UNKNOWN})
    if advice:
        docs.append({'slot':'recommendation','audience':'读者','body':ADVICE})
    return AttachmentAnalysisDraftV1.model_validate({'claims':[
        {'source_refs':[REF],'document':doc} for doc in docs]})


class Completion:
    def __init__(self, *, reject_advice=False, failure=None):
        self.calls=[]
        self.reject_advice=reject_advice
        self.failure=failure

    def complete(self, request):
        data=json.loads(request.prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])
        self.calls.append((request,data))
        if data.get('task')=='request_coverage':
            assert 'json' in request.prompt.lower(), 'Provider JSON mode requires an explicit JSON instruction.'
            if self.failure:
                if isinstance(self.failure,Exception):
                    raise self.failure
                return self.failure
            by_body={c['content'].get('body'):c['id'] for c in data['candidates']}
            units=[]
            for unit in data['request_units']:
                body=ADVICE if '建议' in unit['text'] else UNKNOWN
                present=body in by_body
                units.append({'id':unit['id'],'status':('answered' if body==ADVICE else 'uncertain') if present else 'unfulfilled',
                    'claims':[by_body[body]] if present else [],
                    'explanation':'已明确未知和需要补充的检查记录。' if present else '未提供该要求对应的实质内容。'})
            return json.dumps({'units':units},ensure_ascii=False)
        candidates=data.get('candidates',[{'id':'single','claim':data.get('claim')}])
        values=[]
        for candidate in candidates:
            cid=candidate['id']
            local=[u for u in data['review_units'] if u.get('candidate_id', 'single')==cid]
            receipt=json.loads(minimum_response(local,candidate['claim']['statement_kind']))['units']
            if self.reject_advice and candidate['claim']['content'].get('body')==ADVICE:
                receipt[0].update(verdict='unsupported',reason='irrelevant_proposal',gap='该建议与本次要求不相关。')
            values.extend(receipt)
        return json.dumps({'units':values},ensure_ascii=False)


def analyze(proposal, completion=None, request=None):
    request=request or handoff()
    completion=completion or Completion()
    service=AttachmentFullTextAnalysisCoordinator(verifier=ClaimVerifierV2(
        semantic_verifier=BatchAttachmentSemanticEntailmentVerifier(completion)))
    result=service.analyze(request,produced_at=NOW+timedelta(seconds=3),strategy=AttachmentDraftStrategy(proposal))
    assert result.artifact is not None
    return result.artifact,completion,request


def test_missing_requests_are_reported_even_with_advice_slot_and_verified_facts():
    proposal=draft(advice=True)
    artifact,completion,request=analyze(proposal)
    verified={c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims}
    gaps=artifact.request_coverage.missing(verified)
    assert [gap.requirement_id for gap in gaps]==['R1','R2']
    review=attachment_draft_review(proposal,artifact,request.evidence)
    assert len(review.missing_requirements)==2 and not review.rejected_documents
    assert review.allowed_source_refs==(REF,)
    assert artifact.analysis_output.outcome=='deliverable_with_limitations'
    assert sum(call[1].get('task')=='request_coverage' for call in completion.calls)==1
    coverage_input=completion.calls[0][1]
    assert all(c['content'].get('body')!=SOURCE for c in coverage_input['candidates'])
    assert coverage_input['evidence'][0]['text']==SOURCE
    assert all(c['evidence_ids'] for c in coverage_input['candidates'])


def test_grounded_unknown_with_specific_information_needed_can_cover_request():
    proposal=draft(unknown=True,advice=True)
    artifact,_,request=analyze(proposal)
    assert not artifact.request_coverage.missing({c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims})
    assert attachment_draft_review(proposal,artifact,request.evidence) is None
    delivered=AttachmentFullTextDeliveryCoordinator().deliver(request.evidence,artifact,
        locale='zh-CN',timezone='Asia/Shanghai',observed_at=NOW+timedelta(seconds=4))
    assert delivered.answer_view is not None
    assert UNKNOWN in delivered.answer_view.model_dump_json()


def test_requirement_is_lost_when_its_advice_is_removed_by_semantic_verification():
    proposal=draft(unknown=True,advice=True)
    artifact,_,request=analyze(proposal,Completion(reject_advice=True))
    coverage=artifact.request_coverage
    assert all(item.status in {'answered','uncertain'} for item in coverage.items)
    gaps=coverage.missing({c.claim_id for c in artifact.snapshot_result.snapshot.verified_claims})
    assert [gap.requirement_id for gap in gaps]==['R3']
    review=attachment_draft_review(proposal,artifact,request.evidence)
    assert len(review.rejected_documents)==1 and len(review.missing_requirements)==1
    delivered=AttachmentFullTextDeliveryCoordinator().deliver(request.evidence,artifact,
        locale='zh-CN',timezone='Asia/Shanghai',observed_at=NOW+timedelta(seconds=4))
    assert delivered.answer_view.status=='partial'
    assert '未完成请求' in delivered.answer_view.model_dump_json()


@pytest.mark.parametrize('failure,reason', [
    ('{"units":[]}', 'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'),
    ('{"units":[{"id":"R1","status":"answered","claims":["foreign"]}]}', 'ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH'),
    (TimeoutError('provider timeout'), 'ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT'),
    (RuntimeError('MODEL_PROVIDER_REJECTED'), 'ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED'),
])
def test_coverage_failure_is_technical_not_a_false_missing_content_judgment(failure,reason):
    request=handoff('说明当前执行状态')
    proposal=draft(unknown=True,advice=True)
    artifact,_,_=analyze(proposal,Completion(failure=failure),request)
    assert artifact.request_coverage.failure_code==reason
    assert not artifact.request_coverage.items
    assert attachment_draft_review(proposal,artifact,request.evidence) is None
    assert 'ATTACHMENT_REQUEST_COVERAGE_UNAVAILABLE' in artifact.snapshot_result.snapshot.limitations


def test_coverage_output_budget_fails_before_provider_and_keeps_request_units():
    request=handoff()
    analysis_input=AnalysisHandoffServiceV2().prepare(request).analysis_input
    candidates=AttachmentDraftStrategy(draft()).propose(analysis_input)
    completion=Completion()
    verifier=BatchAttachmentSemanticEntailmentVerifier(completion,max_output_tokens=16)
    receipt=verifier.review_request_coverage(analysis_input,candidates)
    assert receipt.failure_code=='ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED'
    assert not completion.calls
    assert ''.join(text for _,text in request_coverage_units(request.directive))==request.directive.resolved_query


@pytest.mark.parametrize('recovers', [True, False])
def test_coverage_protocol_repair_receives_trusted_detail_and_preserves_missing_content(recovers):
    request=handoff('说明当前执行状态；列出待确认资料。')
    analysis_input=AnalysisHandoffServiceV2().prepare(request).analysis_input
    candidates=AttachmentDraftStrategy(draft()).propose(analysis_input)
    calls=[]

    class IncompleteReceipt:
        def complete(self, invocation):
            calls.append(invocation)
            data=json.loads(invocation.prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])
            units=data['request_units'] if recovers and len(calls)==2 else data['request_units'][:1]
            return json.dumps({'units':[{'id':unit['id'],'status':'unfulfilled','claims':[],
                'explanation':'缺少该要求的实质内容。'} for unit in units]},ensure_ascii=False)

    result=BatchAttachmentSemanticEntailmentVerifier(IncompleteReceipt(),repair_protocol=True,
        max_output_tokens=2048).review_request_coverage(analysis_input,candidates)
    assert [call.operation for call in calls]==['verification_reduce','verification_repair']
    assert 'coverage must assess every request unit exactly once' in calls[1].prompt
    assert 'json' in calls[0].prompt.lower()
    assert calls[0].prompt.split('VERIFICATION_DATA_START\n')[1]==calls[1].prompt.split('VERIFICATION_DATA_START\n')[1]
    if recovers:
        assert result.failure_code is None
        assert len(result.missing(set()))==2  # Protocol repair does not fill business content.
    else:
        assert result.failure_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'
        assert not result.items


@pytest.mark.parametrize('selector', ['registered_default', 'shared_available'])
def test_unresolved_required_dimension_selector_cannot_silently_pass_coverage(selector):
    from app.domain.query_routing.analysis_directive import AnalysisDimensionRequirement
    request = handoff()
    analysis_input = AnalysisHandoffServiceV2().prepare(request).analysis_input
    requirement = AnalysisDimensionRequirement(
        requirement_id='required-dimensions', selector=selector,
        template_ref='registered-template' if selector == 'registered_default' else None)
    directive = analysis_input.directive.model_copy(update={'dimension_requirements': (requirement,)})
    analysis_input = analysis_input.model_copy(update={'directive': directive})
    candidates = AttachmentDraftStrategy(draft()).propose(analysis_input)
    completion = Completion()
    receipt = BatchAttachmentSemanticEntailmentVerifier(completion).review_request_coverage(analysis_input, candidates)
    assert receipt.failure_code == 'ATTACHMENT_REQUEST_COVERAGE_REQUIREMENTS_UNRESOLVED'
    assert not receipt.items and not completion.calls


@pytest.mark.parametrize('failure', [TimeoutError('provider timeout'), RuntimeError('MODEL_PROVIDER_REJECTED'),
    '{"units":[{"id":"R1","status":"answered","claims":["foreign"]}]}'])
def test_fatal_coverage_failure_cannot_be_reopened_by_an_adjacent_semantic_rejection(failure):
    proposal=draft(unknown=True,advice=True)
    artifact,_,request=analyze(proposal,Completion(failure=failure,reject_advice=True),handoff('给出建议'))
    assert artifact.request_coverage.failure_code in {
        'ATTACHMENT_SEMANTIC_VERIFIER_TIMEOUT','ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH',
        'ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_REJECTED'}
    assert any(item.reason_code=='ATTACHMENT_SEMANTIC_NOT_ENTAILED'
               for item in artifact.snapshot_result.snapshot.rejected_claims)
    assert attachment_draft_review(proposal,artifact,request.evidence) is None


@pytest.mark.anyio
@pytest.mark.parametrize('mode',['complete','decline','foreign_source'])
async def test_real_loop_fills_missing_content_and_delivers_actual_unknown_and_advice(tmp_path,mode):
    from app.application.answer_view_projector_v1 import attachment_compatibility_text
    from app.application.bounded_chat_agent import BoundedChatAgent
    from app.schemas.events import AnswerDeltaEvent,DoneEvent
    from app.tests.test_bounded_chat_agent import Adapter,request as chat_request,setup
    query='说明当前执行状态；列出待确认资料；给出后续建议。'
    chat=chat_request(attachment_refs=[REF]).model_copy(update={'message':query})
    store,run_id=setup(tmp_path,chat)
    proposal=draft(advice=True)
    complete=draft(unknown=True,advice=True)
    extra=complete.claims[3].model_dump(mode='json')
    if mode=='foreign_source':
        extra['source_refs']=['outside-source']
    repair=(None,{'content':'无法完成'}) if mode=='decline' else ('revise_attachment_analysis',{'additions':[extra]})
    adapter=Adapter([('read_attachment',{'attachment_ref':REF}),
        ('submit_attachment_analysis',{'draft':proposal.model_dump(mode='json')}),repair])
    seen=[]
    async def delegate(req,**kwargs):
        candidate=kwargs['attachment_analysis_draft']
        artifact,_,controlled_request=analyze(candidate,request=handoff(query))
        seen.append(artifact)
        review=attachment_draft_review(candidate,artifact,controlled_request.evidence)
        if review is not None:
            kwargs['attachment_draft_review_consumer'](review)
        delivered=AttachmentFullTextDeliveryCoordinator().deliver(controlled_request.evidence,artifact,
            locale='zh-CN',timezone='Asia/Shanghai',observed_at=NOW+timedelta(seconds=4))
        kwargs['delivery_view_consumer'](delivered.answer_view)
        yield AnswerDeltaEvent(content=attachment_compatibility_text(delivered.answer_view))
        yield DoneEvent(request_id='req-1',latency_ms=1)
    source=NS(source_id=REF,text=SOURCE,content_sha256='b'*64,
        text_sha256=hashlib.sha256(SOURCE.encode()).hexdigest(),source_version='1')
    agent=BoundedChatAgent(store=store,run_id=run_id,guard=lambda:[],query=None,
        read_sources=lambda:[source],bind_sources=lambda _:None)
    events=[event async for event in agent.stream(chat,runtime=NS(resolve=lambda *args:adapter),
        sources=None,legacy=delegate,request_id_override='req-1')]
    state=store.read(run_id)
    assert len(adapter.inputs)==3
    feedback=json.loads([m for m in adapter.inputs[-1]['messages'] if m['role']=='tool'][-1]['content'])
    assert len(feedback['missing_requirements'])==2
    assert feedback['allowed_source_refs']==[REF]
    answer=''.join(event.content for event in events if event.type=='answer_delta')
    if mode=='complete':
        assert len(seen)==2 and UNKNOWN in answer and ADVICE in answer
        assert '未完成请求' not in answer and state['execution_progress']['status']=='completed'
        assert not any(event.type=='error' for event in events)
        assert state['analysis_draft']['claims'][:3]==proposal.model_dump(mode='json')['claims'][:3]
    elif mode=='decline':
        assert len(seen)==1 and state['execution_progress']['status']=='limited'
        assert '未完成请求' in answer and UNKNOWN not in answer
    else:
        assert len(seen)==1 and state['error']=='AGENT_ATTACHMENT_OUT_OF_SCOPE'
        assert any(event.type=='error' for event in events)
