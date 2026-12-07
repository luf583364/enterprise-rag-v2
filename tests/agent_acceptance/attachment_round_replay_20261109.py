"""Offline replay of captured synthetic verification; never invokes a provider."""
import hashlib
import json
import sys
from collections import defaultdict, deque
from datetime import timedelta
from pathlib import Path
from threading import Lock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'apps/api'))
from app.tests.test_attachment_full_text_analysis import _request, NOW
from app.tests.test_attachment_execution_evidence_contract import _payload
from app.domain.agent_run.analysis_handoff import AnalysisHandoffRequestV2
from app.domain.agent_run.attachment_analysis_draft import AttachmentAnalysisDraftV1
from app.application.analysis.attachment_draft_strategy import AttachmentDraftStrategy
from app.application.analysis.attachment_full_text_analysis import AttachmentFullTextAnalysisCoordinator
from app.application.delivery.attachment_full_text_delivery import AttachmentFullTextDeliveryCoordinator
from app.application.analysis.attachment_semantic_entailment_verifier import BatchAttachmentSemanticEntailmentVerifier
from app.application.delivery.answer_view_projector_v1 import DeterministicAnswerViewProjectorV1
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2


def data(prompt):
    return json.loads(prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])


def key(value):
    if value.get('task') == 'request_coverage':
        value = {**value, 'candidates': [{**c, 'evidence_ids': sorted(c['evidence_ids'])} for c in value['candidates']]}
    return json.dumps({k: value[k] for k in ('task', 'claim', 'candidates', 'review_units') if k in value},
                      ensure_ascii=False, sort_keys=True)


def replay(folder):
    state = json.loads((folder / 'state.json').read_text(encoding='utf-8'))
    ref, source = next(iter(state['sources'].items()))
    draft = AttachmentAnalysisDraftV1.model_validate(state['analysis_draft'])
    fixed_ref = 'att_aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
    draft = AttachmentAnalysisDraftV1.model_validate_json(draft.model_dump_json().replace(ref, fixed_ref))
    payload = _payload()
    excerpts = tuple(payload.excerpts[0].model_copy(update={
        'chunk_id': cid.replace(ref, fixed_ref), 'segment_id': str(index), 'file_name': source['file_name'],
        'text': text, 'content_hash': hashlib.sha256(text.encode()).hexdigest(),
        'char_start': 0, 'char_end': len(text), 'page': None,
        'heading_path': tuple(source['read_locators'][cid]['heading_path']),
        'source_span': source['read_locators'][cid]['source_span'],
    }) for index, (cid, text) in enumerate(source['read_chunks'].items()))
    base = _request(payload=payload.model_copy(update={'excerpts': excerpts,
        'total_chunks': len(excerpts), 'processed_chunks': len(excerpts)}))
    directive = base.directive.model_copy(update={'resolved_query': state['payload']['message']})
    request = AnalysisHandoffRequestV2.create(**{**base.model_dump(exclude={'schema_version','content_hash'}),
        'directive': directive, 'directive_decision': base.directive_decision.model_copy(update={'directive_ref': directive.to_ref()})})
    responses = defaultdict(deque)
    lock = Lock()
    replayed = []
    for line in (folder/'model-wire.jsonl').read_text(encoding='utf-8').splitlines():
        wire = json.loads(line)
        prompt = ''.join(m.get('content') or '' for m in wire['request']['messages'])
        if 'VERIFICATION_DATA_START\n' in prompt:
            responses[key(data(prompt))].append((data(prompt), wire['response']['choices'][0]['message']['content']))

    class Recorded:
        def complete(self, invocation):
            current = data(invocation.prompt)
            with lock:
                if not responses[key(current)]:
                    (folder / ('replay-unmatched-' + hashlib.sha256(key(current).encode()).hexdigest()[:8] + '.json')).write_text(
                        json.dumps(current, ensure_ascii=False, indent=2), encoding='utf-8')
                    raise AssertionError('No exact recorded response')
                original, response = responses[key(current)].popleft()
                replayed.append(key(current))
            # Replay is valid only for identical selected source text/quote banks.
            def texts(value):
                return [[q['text'] for q in e['quotes']] if 'quotes' in e else e['text'] for e in value['evidence']]
            if texts(current) != texts(original):
                (folder / ('replay-order-' + hashlib.sha256(key(current).encode()).hexdigest()[:8] + '.json')).write_text(
                    json.dumps({'current': current, 'original': original}, ensure_ascii=False, indent=2), encoding='utf-8')
                raise AssertionError('Source order differs')
            return response

    analysis = AttachmentFullTextAnalysisCoordinator(verifier=ClaimVerifierV2(semantic_verifier=
        BatchAttachmentSemanticEntailmentVerifier(Recorded(), max_input_tokens=393216,
            max_output_tokens=32768, max_duration_ms=300000, repair_protocol=True))).analyze(
                request, produced_at=NOW+timedelta(seconds=3), strategy=AttachmentDraftStrategy(draft))
    assert analysis.artifact is not None
    assert not any(responses.values()), 'Every captured verification attempt must be replayed'
    assert analysis.artifact.request_coverage.failure_code is None
    assert all(c.reason_code != 'ATTACHMENT_SEMANTIC_VERIFIER_PROVIDER_UNAVAILABLE'
               for c in analysis.artifact.snapshot_result.snapshot.rejected_claims)
    (folder/'replay-analysis.json').write_text(analysis.artifact.model_dump_json(indent=2), encoding='utf-8')

    class Capture(DeterministicAnswerViewProjectorV1):
        def project(self, *args):
            view = super().project(*args)
            (folder/'replay-view.json').write_text(view.model_dump_json(indent=2), encoding='utf-8')
            return view

    delivered = AttachmentFullTextDeliveryCoordinator(projector=Capture(attachment_document_template_enabled=True)).deliver(
        request.evidence, analysis.artifact, locale='zh-CN', timezone='Asia/Shanghai', observed_at=NOW+timedelta(seconds=4))
    print(delivered.outcome, delivered.reason_codes)
    (folder/'replay-summary.json').write_text(json.dumps({'model_calls_replayed': len(replayed),
        'network_calls': 0, 'outcome': delivered.outcome, 'reason_codes': delivered.reason_codes}, indent=2), encoding='utf-8')
    return delivered


if __name__ == '__main__':
    replay(ROOT / 'tests/attachment_round_20261109' / (sys.argv[1] if len(sys.argv)>1 else 'after'))
