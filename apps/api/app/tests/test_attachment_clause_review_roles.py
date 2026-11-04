"""Candidate clause isolation and typed advice boundaries, not a semantic oracle."""
import json
from pathlib import Path

import pytest

from app.application.attachment_semantic_entailment_verifier import AttachmentSemanticEntailmentVerifier
from app.application.attachment_verification_alignment import (
    AlignmentPayload, minimum_response, quote_bank, review_units, validate_alignment,
)
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.tests.test_attachment_semantic_entailment_verifier import _claim


def test_candidate_comma_units_preserve_offsets_and_source_sentence_context():
    body = '甲与乙都重要，它们分别对应两个结果；线上交流往往有限，因此不能绝对化。文件为a.docx，数值3.14。'
    document = AttachmentDocumentContentV2(slot='finding', title='内容', body=body)
    units = [unit for unit in review_units(document, document.claim_text, 'fact')
             if unit['path'] == 'claim.content.body']
    assert [unit['text'] for unit in units] == [
        '甲与乙都重要，', '它们分别对应两个结果；', '线上交流往往有限，', '因此不能绝对化。',
        '文件为a.docx，', '数值3.14。']
    assert ''.join(unit['text'] for unit in units) == body
    assert all(body[unit['start']:unit['end']] == unit['text'] for unit in units)
    sources, _ = quote_bank({'E1': body})
    assert sources['E1'][0]['text'] == '甲与乙都重要，它们分别对应两个结果；'
    assert ''.join(quote['text'] for quote in sources['E1']) == body


@pytest.mark.parametrize('boundary', ['。', '；', ';'])
def test_only_first_typed_action_sentence_can_be_accepted_as_pure_proposal(boundary):
    body = f'建议每周记录一次，用完整句子表达{boundary}材料另外说明一种复述方法。'
    document = AttachmentDocumentContentV2(slot='recommendation', body=body, audience='读者')
    units = review_units(document, document.claim_text, 'recommendation')
    body_units = [unit for unit in units if unit['path'] == 'claim.content.body']
    assert [unit['review_role'] for unit in body_units] == [
        'proposal_with_embedded_facts', 'proposal_with_embedded_facts', 'embedded_factual_context']
    value = json.loads(minimum_response(units, 'recommendation'))
    second = next(unit for unit in value['units'] if unit['id'] == body_units[-1]['id'])
    assert second['reason'] == 'source_support'
    second['reason'] = 'proposal'
    with pytest.raises(ValueError, match='embedded-fact review'):
        validate_alignment(AlignmentPayload.model_validate(value), units,
                           {'Q1': ('E1', '材料另外列出复述方法。')}, 'recommendation')


def test_raw_and_record_advice_are_not_reclassified_by_document_sentence_rule():
    raw = '建议记录。建议复述。'
    record = AttachmentRecordSetV1(title='建议', columns=('行动', '来源'), rows=((raw, '补充建议'),))
    for content, text in ((None, raw), (record, record.claim_text)):
        units = review_units(content, text, 'recommendation')
        assert all(unit['review_role'] != 'embedded_factual_context' for unit in units)
        assert validate_alignment(AlignmentPayload.model_validate(json.loads(minimum_response(units, 'recommendation'))),
                                  units, {'Q1': ('E1', '原文列出记录与复述。')}, 'recommendation') is None


def test_only_neutral_advice_labels_can_use_presentation_without_a_quote():
    document = AttachmentDocumentContentV2(slot='recommendation', audience='读者',
        body='建议检查阀门。已出现泄漏。（补充建议）')
    units = review_units(document, document.claim_text, 'recommendation')
    value = json.loads(minimum_response(units, 'recommendation'))
    bank = {'Q1': ('E1', '原文列出阀门检查和泄漏。')}
    labels = [unit for unit in units if unit.get('neutral_label')]
    assert [unit['text'] for unit in labels] == ['（补充建议）', '读者']
    for decision in value['units']:
        if any(unit['id'] == decision['id'] for unit in labels):
            decision.update(reason='presentation', evidence=[])
    assert validate_alignment(AlignmentPayload.model_validate(value), units, bank, 'recommendation') is None
    assertion = next(unit for unit in units if unit['text'] == '已出现泄漏。')
    next(decision for decision in value['units'] if decision['id'] == assertion['id'])['reason'] = 'presentation'
    with pytest.raises(ValueError, match='cannot bypass review'):
        validate_alignment(AlignmentPayload.model_validate(value), units, bank, 'recommendation')


@pytest.mark.parametrize('wire_index', [7, 8, 15, 16])
def test_actual46_neutral_label_receipts_replay_without_changing_semantic_verdicts(wire_index):
    evidence = Path(__file__).resolve().parents[4] / 'docs/reports/agent-comprehensive-20261102/evidence'
    wire = json.loads((evidence / 'dsh-comparison-integrated46-1-model-wire.json').read_text(encoding='utf-8'))
    call = wire[wire_index]
    prompt = next(message['content'] for message in call['request']['messages']
                  if 'VERIFICATION_DATA_START\n' in message.get('content', ''))
    data = json.loads(prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])
    receipt = AlignmentPayload.model_validate_json(call['response']['choices'][0]['message']['content'])
    bank = {quote['id']: (item['evidence_id'], quote['text'])
            for item in data['evidence'] for quote in item['quotes']}
    for candidate in data['candidates']:
        prefix = candidate['id'] + '.'
        local = AlignmentPayload(units=tuple(unit.model_copy(update={'id': unit.id.removeprefix(prefix)})
            for unit in receipt.units if unit.id.startswith(prefix)))
        original_units = [{**unit, 'id': unit['id'].removeprefix(prefix)}
                          for unit in data['review_units'] if unit['id'].startswith(prefix)]
        with pytest.raises(ValueError):
            validate_alignment(local, original_units, bank, 'recommendation')
        document = AttachmentDocumentContentV2.model_validate(candidate['claim']['content'])
        current_units = review_units(document, document.claim_text, 'recommendation')
        assert [(u['id'], u['text'], u['start'], u['end']) for u in current_units] == [
            (u['id'], u['text'], u['start'], u['end']) for u in original_units]
        assert validate_alignment(local, current_units, bank, 'recommendation') is None


def test_wrong_proposal_reason_uses_existing_single_protocol_repair():
    document = AttachmentDocumentContentV2(slot='recommendation', audience='读者',
        body='建议每周记录一次，用完整句子表达。材料另外说明一种复述方法。')
    source, claim = _claim(text=document.claim_text, evidence_text='材料列出记录经历和复述方法。')
    claim = claim.model_copy(update={'statement_kind': 'recommendation'})
    requests = []

    class Completion:
        def complete(self, request):
            requests.append(request)
            data = json.loads(request.prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])
            value = json.loads(minimum_response(data['review_units'], 'recommendation'))
            if len(requests) == 1:
                for unit in value['units']:
                    unit['reason'] = 'proposal'
            return json.dumps(value)

    result = AttachmentSemanticEntailmentVerifier(Completion(), repair_protocol=True).verify(claim, source.evidence)
    assert result.outcome == 'supported'
    assert [request.operation for request in requests] == ['verification_reduce', 'verification_repair']


def test_actual44_second_sentence_proposal_cannot_pass_the_new_role_guard():
    evidence = Path(__file__).resolve().parents[4] / 'docs/reports/agent-comprehensive-20261102/evidence'
    wire = json.loads((evidence / 'dsh-comparison-integrated44-1-model-wire.json').read_text(encoding='utf-8'))
    call = wire[7]
    prompt = next(message['content'] for message in call['request']['messages']
                  if 'VERIFICATION_DATA_START\n' in message.get('content', ''))
    data = json.loads(prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])
    candidate = next(candidate for candidate in data['candidates'] if candidate['id'] == 'C1')
    document = AttachmentDocumentContentV2.model_validate(candidate['claim']['content'])
    actual = json.loads(call['response']['choices'][0]['message']['content'])
    original_verdict = next(unit for unit in actual['units'] if unit['id'] == 'C1.U2')
    assert original_verdict['reason'] == 'proposal' and original_verdict['verdict'] == 'supported'
    units = review_units(document, document.claim_text, 'recommendation')
    contextual = [unit for unit in units if unit['review_role'] == 'embedded_factual_context']
    assert len(contextual) == 1
    assert contextual[0]['text'] == '长期坚持书写本身也是在锻炼第三视角的表达能力。'
    # Apply the saved faulty reason to the same exact explanatory clause under
    # the new server unit IDs. This is not a new model response or quality run.
    value = json.loads(minimum_response(units, 'recommendation'))
    next(unit for unit in value['units'] if unit['id'] == contextual[0]['id'])['reason'] = original_verdict['reason']
    bank = {quote['id']: (item['evidence_id'], quote['text']) for item in data['evidence'] for quote in item['quotes']}
    with pytest.raises(ValueError, match='embedded-fact review'):
        validate_alignment(AlignmentPayload.model_validate(value), units, bank, 'recommendation')
