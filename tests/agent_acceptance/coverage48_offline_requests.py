"""Capture eight initial production-verifier prompts with local fixtures only.

No execution switch, ASGI import, credentials, provider adapter, or network call.
Expected files are hashed as bytes only and never supplied to the verifier.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'tests/agent_comprehensive_runtime/python-packages'))
sys.path.insert(0, str(ROOT/'apps/api'))

from semantic_focus46_preflight import FIXTURES, load_inputs
from app.application.analysis.attachment_semantic_entailment_verifier import AttachmentSemanticEntailmentVerifier
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.domain.agent_run.analysis_candidates import CandidateClaimV1
from app.domain.agent_run.claims import ClaimScopeV2
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.tests._analysis_v2_fixtures import attachment_input


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class Captured(BaseException):
    """Stop before any response/repair; deliberately outside provider exceptions."""


class OfflineCapture:
    def __init__(self):
        self.requests=[]

    def complete(self, request):
        self.requests.append(request)
        raise Captured()


def main():
    inputs=load_inputs()
    coverage_bytes=(FIXTURES/'coverage-inputs.json').read_bytes()
    coverage_manifest=json.loads((FIXTURES/'coverage-manifest.json').read_text(encoding='utf-8'))
    assert digest(coverage_bytes)==coverage_manifest['files']['coverage-inputs.json']
    coverage=json.loads(coverage_bytes)
    frozen_manifest=json.loads((FIXTURES/'manifest.json').read_text(encoding='utf-8'))
    asset_hashes={name:digest((FIXTURES/name).read_bytes()) for name in (
        'inputs.json','expected.json','real46-source.json','manifest.json',
        'coverage-inputs.json','coverage-expected.json','coverage-manifest.json')}
    assert asset_hashes['expected.json']==frozen_manifest['assets']['expected.json']['sha256']
    assert asset_hashes['coverage-expected.json']==coverage_manifest['files']['coverage-expected.json']
    cases=[]
    synthetic=inputs[1]['source_text']
    for spec in coverage['cases']:
        cases.append({'id':spec['id'],'kind':'coverage','source_text':synthetic,
                      'documents':coverage['common_documents']+spec['additional_documents']})
    cases.extend({'id':case['case_id'],'kind':'entailment',**case} for case in inputs)
    captured=[]
    for index,case in enumerate(cases,1):
        data=attachment_input(text=case['source_text'])
        item=data.evidence.items[0];source=item.candidate
        completion=OfflineCapture()
        # Capture-only ceilings ensure prompt construction is not blocked by a
        # historical small test budget. They are NOT provider/publication config.
        verifier=AttachmentSemanticEntailmentVerifier(completion,max_input_tokens=128000,
            max_output_tokens=32768,max_duration_ms=60000,repair_protocol=True)
        if case['kind']=='coverage':
            data=data.model_copy(update={'directive':data.directive.model_copy(
                update={'resolved_query':coverage['request']})})
            draft=AttachmentAnalysisDraftV1.model_validate({'claims':[
                {'statement_kind':'recommendation' if doc['slot']=='recommendation' else 'fact',
                 'source_refs':[source.content.attachment_ref],
                 'source_chunk_ids':[source.content.chunk_id],'document':doc}
                for doc in case['documents']]})
            candidates=AttachmentDraftStrategy(draft).propose(data)
            invoke=lambda:verifier.review_request_coverage(data,candidates)
        else:
            content=case['candidate_content']
            text=AttachmentDocumentContentV2.model_validate(content).claim_text if isinstance(content,dict) else content
            claim=CandidateClaimV1(claim_id='offline-'+case['id'],statement_kind=case['statement_kind'],
                text=text,verification_mode='semantic_entailment',evidence_ids=(item.evidence_id,),
                scope=ClaimScopeV2(subject_refs=source.subject_refs,entity_refs=source.entity_refs,
                    period_start=source.temporal_scope.period_start,period_end=source.temporal_scope.period_end,
                    data_as_of=source.freshness.data_as_of))
            invoke=lambda:verifier.verify(claim,data.evidence)
        try:invoke()
        except Captured:pass
        assert len(completion.requests)==1, (case['id'],'no initial prompt captured')
        request=completion.requests[0]
        assert request.operation=='verification_reduce'
        payload=json.loads(request.prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])
        canonical_request=dataclasses.asdict(request)
        assert json.loads(json.dumps(canonical_request,ensure_ascii=False))==canonical_request
        evidence_text=''.join(part['text'] for part in payload['evidence'][0]['quotes']) if case['kind']=='entailment' else payload['evidence'][0]['text']
        assert evidence_text==case['source_text']
        if case['kind']=='coverage':
            assert payload['request']==coverage['request']
            assert len(payload['candidates'])==len(case['documents'])
            # Native strategy orders candidates by its own stable IDs; compare
            # complete content occurrence sets without rewriting that order.
            expected_contents=sorted(AttachmentDocumentContentV2.model_validate(doc).claim_text
                                     for doc in case['documents'])
            actual_contents=sorted(AttachmentDocumentContentV2.model_validate(candidate['content']).claim_text
                                   for candidate in payload['candidates'])
            assert actual_contents==expected_contents
            consistency={'candidate_count':len(case['documents']),'all_frozen_document_fields_preserved':True,
                         'request_exactly_matches_frozen':True,
                         'candidate_order':'native_strategy_order_unmodified'}
        else:
            actual=payload['claim'].get('content',payload['claim'].get('text'))
            if isinstance(case['candidate_content'],dict):
                assert all(actual[key]==value for key,value in case['candidate_content'].items())
            else:assert actual==case['candidate_content']
            consistency={'candidate_content_preserved':True,'statement_kind':case['statement_kind']}
        captured.append({'ordinal':index,'case_id':case['id'],'task_kind':case['kind'],
            'prompt':request.prompt,'prompt_sha256_utf8':digest(request.prompt.encode('utf-8')),
            'completion_request':canonical_request,
            'checks':{'completion_request_json_roundtrip':True,'verification_data_json_valid':True,
                      'initial_only':True,'source_text_exact':True,**consistency},
            'source_text_sha256_utf8':digest(case['source_text'].encode('utf-8')),
            'metadata':{'origin':'offline_test_fixture_NOT_actual_API_admission',
                'fixture_built_at':data.evidence.built_at.isoformat(),
                'fixture_reference_date':case.get('verification_date'),
                'fixture_source_content_hash':source.content.source_content_hash,
                'fixture_manifest_hash':source.content.manifest_hash,
                'metadata_hashes_are_not_original_docx_hashes':True}})
    production_paths=['apps/api/app/application/analysis/attachment_semantic_entailment_verifier.py',
        'apps/api/app/application/analysis/attachment_verification_alignment.py',
        'apps/api/app/application/analysis/attachment_draft_strategy.py']
    output={'status':'OFFLINE_INITIAL_PROMPTS_CAPTURED_NOT_SENT',
        'planned_provider_model':'deepseek-flash','provider_configuration_validated':False,
        'network_calls':0,'model_calls':0,'asgi_imported':'app.main' in sys.modules,
        'expected_data_used_for_prompt':False,'asset_sha256':asset_hashes,
        'production_sha256':{path:digest((ROOT/path).read_bytes()) for path in production_paths},
        'original_docx_sha256_from_frozen_manifest':frozen_manifest['real_original_sha256'],
        'metadata_boundary':'Source text bytes and candidate content are frozen originals; actor, source ID, versions, hashes and built_at come from clearly labeled local test fixtures, not real API source admission. No claim of provider acceptance, token usage or quality.',
        'capture_budget_is_local_only':True,'case_count':len(captured),'cases':captured}
    assert not output['asgi_imported'] and len(captured)==8
    target=ROOT/'docs/reports/agent-comprehensive-20261102/evidence/coverage48-offline-requests.json'
    target.write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'output':str(target),'sha256':digest(target.read_bytes()),'cases':len(captured),
                      'network_calls':0,'model_calls':0},ensure_ascii=False))


if __name__=='__main__':main()
