"""Mechanical alignment/protocol tests. Fake verdicts do not establish semantic accuracy."""
import copy
import json
from pathlib import Path

import pytest

from app.application.attachment_semantic_entailment_verifier import AttachmentSemanticEntailmentVerifier
from app.application.attachment_verification_alignment import quote_bank, review_units, segments
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.tests.test_attachment_semantic_entailment_verifier import _claim


def data(request):
    return json.loads(request.prompt.split('VERIFICATION_DATA_START\n')[1].split('\nVERIFICATION_DATA_END')[0])


def positive(payload):
    quote = payload['evidence'][0]['quotes'][0]['id']
    units = []
    for unit in payload['review_units']:
        reason = ('presentation' if unit['presentation_allowed'] else
                  'proposal' if payload['claim']['statement_kind'] == 'recommendation' else 'source_support')
        units.append({'id': unit['id'], 'verdict': 'supported', 'reason': reason,
                      'evidence': [quote]})
    return {'outcome': 'supported', 'units': units}


class Completion:
    def __init__(self, respond=positive):
        self.respond, self.requests = respond, []

    def complete(self, request):
        self.requests.append(request)
        result = self.respond(data(request)) if callable(self.respond) else self.respond
        return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)


def run(response=positive, *, text='A fact.', source_text='A fact.', kind='fact'):
    source, claim = _claim(text=text, evidence_text=source_text)
    claim = claim.model_copy(update={'statement_kind': kind})
    completion = Completion(response)
    result = AttachmentSemanticEntailmentVerifier(completion).verify(claim, source.evidence)
    return result, completion


@pytest.mark.parametrize('text,source,expected', [
    ('应急演练的结论偏差较小。', '应急演练通常结论偏差较小。', 'unsupported'),
    ('Network checks report delays.', 'Network checks usually report delays.', 'unsupported'),
    ('应急演练常常结论偏差较小。', '应急演练通常结论偏差较小。', 'supported'),
    ('Network checks often report delays.', 'Network checks usually flag delays.', 'supported'),
    ('Network checks sometimes report delays.', 'Network checks usually report delays.', 'unsupported'),
    ('通常情况下，结论复核需要记录。', '结论复核通常需要记录。', 'supported'),
    ('应急演练要记录过程。', '应急演练偶尔延迟开始，应急演练要记录过程。', 'supported'),
])
def test_frequency_boundary_on_unique_attested_fact(text, source, expected):
    result, completion = run(text=text, source_text=source)
    assert result.outcome == expected and len(completion.requests) == 1
    if expected == 'unsupported':
        assert result.reason_code == 'ATTACHMENT_SEMANTIC_NOT_ENTAILED'
        assert '频率限定' in result.unsupported_summary


def test_long_private_diagnostics_keep_conditions_and_all_rejected_units():
    gaps = [('The source does not establish the asserted scope. ' * 6)
            + 'The limit applies only to the pilot site.', 'Current renewal is unknown.']
    result, completion = run(lambda payload: {'units': [
        {'id':unit['id'], 'verdict':'unsupported', 'reason':'insufficient',
         'evidence':['Q1'], 'gap':gap}
        for unit, gap in zip(payload['review_units'], gaps, strict=True)
    ]}, text='The program covers all sites。The contract was renewed。')
    assert result.outcome == 'unsupported' and len(completion.requests) == 1
    assert result.reason_code == 'ATTACHMENT_SEMANTIC_NOT_ENTAILED'
    assert result.unsupported_summary == '\n'.join(gaps)


@pytest.mark.parametrize('text,source,verdict,reason,gap', [
    ('Cooling was slightly reduced.', 'Cooling fell by a small amount.', 'supported', 'source_support', None),
    ('Cooling stopped.', 'Cooling fell by a small amount.', 'unsupported', 'contradiction', 'Reduction is not cessation.'),
    ('Restart is allowed.', 'Restart is prohibited.', 'unsupported', 'contradiction', 'The source prohibits restarting.'),
    ('All branches qualify.', 'Only the pilot branch qualifies.', 'unsupported', 'contradiction', 'Only the pilot is covered.'),
    ('The license is active now.', 'The license was active in April 2024.', 'uncertain', 'uncertain', 'Current status is unknown.'),
])
def test_controlled_semantic_receipts_preserve_distinct_meaning_checks(text, source, verdict, reason, gap):
    # A scripted verdict checks the existing receipt contract and repair signal,
    # not the live model's ability to recognize each semantic distinction.
    def respond(payload):
        return {'units': [{'id':payload['review_units'][0]['id'], 'verdict':verdict,
                           'reason':reason, 'evidence':['Q1'], **({'gap':gap} if gap else {})}]}

    result, completion = run(respond, text=text, source_text=source)
    assert result.outcome == ('supported' if verdict == 'supported' else 'unsupported')
    assert result.unsupported_summary == gap
    assert len(completion.requests) == 1


@pytest.mark.parametrize('text', ['A 3.14 value in report.docx。B;C；D\r\nE\n', 'Long sentence without delimiters',
                                  '；\nA。。\rB', '  A。  B '])
def test_segmentation_is_lossless_and_does_not_split_ascii_dots(text):
    parts = list(segments(text))
    assert ''.join(part for _, _, part in parts) == text
    assert all(text[start:end] == part for start, end, part in parts)
    assert all(parts[i][1] == parts[i+1][0] for i in range(len(parts)-1))
    if '3.14' in text:
        assert parts[0][2] == 'A 3.14 value in report.docx。'


def test_all_document_display_text_and_exact_source_are_preserved_once_with_fixed_coordinates():
    content = AttachmentDocumentContentV2(slot='overview', title='Title', body='First。Second;Third\n',
        items=({'text': 'Item', 'children': ['Child']},), note='Note')
    source, claim = _claim(text=content.claim_text, evidence_text='Source 3.14。Next;Last\n')
    before = (claim.model_dump(), source.evidence.model_dump())
    completion = Completion()
    result = AttachmentSemanticEntailmentVerifier(completion).verify(claim, source.evidence)
    payload = data(completion.requests[0])
    assert [unit['path'] for unit in payload['review_units']] == [
        'claim.content.title', 'claim.content.body', 'claim.content.body', 'claim.content.body',
        'claim.content.items[0].text', 'claim.content.items[0].children[0]', 'claim.content.note']
    assert [unit['id'] for unit in payload['review_units']] == [f'U{i}' for i in range(1,8)]
    assert ''.join(u['text'] for u in payload['review_units'] if u['path']=='claim.content.body') == content.body
    assert json.dumps(payload['claim']['content'], ensure_ascii=False, sort_keys=True, separators=(',', ':')) == claim.text
    assert 'text' not in payload['evidence'][0]
    assert ''.join(q['text'] for q in payload['evidence'][0]['quotes']) == source.evidence.items[0].candidate.content.text
    assert before == (claim.model_dump(), source.evidence.model_dump())
    assert result.outcome == 'supported' and result.evidence_ids == claim.evidence_ids
    assert result.verifier_version == 'v4' and len(completion.requests) == 1
    assert set(result.model_dump()).isdisjoint({'units', 'checks', 'evidence_scope'})


@pytest.mark.parametrize('kind', ['fact','inference','recommendation'])
def test_unknown_noncanonical_text_is_fully_retained(kind):
    raw = '{"unfamiliar":"A。B", "extra":"C"}'
    result, completion = run(text=raw, kind=kind)
    payload = data(completion.requests[0])
    assert payload['claim']['text'] == raw
    assert ''.join(u['text'] for u in payload['review_units']) == raw
    assert all(u['path']=='claim.text' for u in payload['review_units'])
    assert result.outcome == 'supported'


def test_mixed_table_retains_row_associations_labels_and_supplementary_positions():
    content = AttachmentRecordSetV1(title='Plan', columns=('Action','Source','Check'),
        rows=(('Write', '原文明确', '补充建议：Write weekly。Record progress'),), supplementary_columns=(2,))
    result, completion = run(text=content.claim_text, kind='recommendation')
    payload = data(completion.requests[0])
    assert payload['claim']['content'] == json.loads(content.claim_text)
    units = payload['review_units']
    assert units[4]['position'] == units[5]['position'] == 'preserved_cell'
    assert [u['position'] for u in units[6:]] == ['supplementary_advice','supplementary_advice']
    assert all(not u['presentation_allowed'] for u in units[4:])
    assert 'NOT pre-approved' in completion.requests[0].prompt
    assert result.outcome == 'supported'  # Protocol only: all original-cell semantics still need model review.


def mutate(change):
    def response(payload):
        value = positive(payload)
        change(value, payload)
        return value
    return response


@pytest.mark.parametrize('change', [
    lambda v,p: v['units'].clear(),
    lambda v,p: v['units'].append(copy.deepcopy(v['units'][0])),
    lambda v,p: v['units'][0].update(id='U99'),
    lambda v,p: v['units'][0].update(verdict='maybe'),
    lambda v,p: v['units'][0].update(reason='made_up'),
    lambda v,p: v['units'][0].update(evidence=[]),
    lambda v,p: v['units'][0].update(evidence=['Q1','Q1']),
    lambda v,p: v['units'][0].update(evidence=[{'id':'Q1','quote':'fabricated'}]),
    lambda v,p: v['units'][0].update(reason='presentation',evidence=[]),
    lambda v,p: v['units'][0].update(reason='proposal',evidence=[]),
    lambda v,p: v['units'][0].update(reason='justified_inference'),
    lambda v,p: v['units'][0].update(gap='Cannot be positive with a gap'),
    lambda v,p: v['units'][0].update(verdict='unsupported',reason='contradiction',gap='Conflict'),
    lambda v,p: v.update(outcome='unsupported'),
    lambda v,p: v.update(checks=['PPPP']),
    lambda v,p: v.update(evidence_scope='supplied_group'),
])
def test_protocol_missing_duplicate_unknown_or_inconsistent_decisions_fail_closed(change):
    result, completion = run(mutate(change))
    assert result.reason_code == 'ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'
    assert not result.evidence_ids and len(completion.requests)==1


@pytest.mark.parametrize('reference', ['Q999', 'E1', 'hidden-canonical-source'])
def test_unknown_quote_ids_cannot_escape_selected_evidence(reference):
    result, _ = run(mutate(lambda v,p:v['units'][0].update(evidence=[reference])))
    assert result.reason_code == 'ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH'


def negative(payload, reason='insufficient', *, references=(), fragment=None):
    value = positive(payload)
    value['outcome'] = 'unsupported'
    value['units'][0].update(verdict='uncertain' if reason=='uncertain' else 'unsupported',
        reason=reason, evidence=list(references), gap='The asserted assigned owner is not identified in the supplied text.')
    if fragment is not None:
        value['units'][0]['fact_fragment'] = fragment
    return value


@pytest.mark.parametrize('reason,refs', [('contradiction',['Q1']), ('insufficient',[]), ('uncertain',[])])
def test_negative_has_candidate_location_source_comparison_or_explicit_gap(reason,refs):
    result, _ = run(lambda p: negative(p,reason,references=refs))
    assert result.reason_code == 'ATTACHMENT_SEMANTIC_NOT_ENTAILED'
    assert 'U1' not in result.unsupported_summary and 'claim.text' not in result.unsupported_summary
    assert 'assigned owner' in result.unsupported_summary


@pytest.mark.parametrize('change', [
    lambda v:v['units'][0].pop('gap'),
    lambda v:v['units'][0].update(gap=' '),
    lambda v:v['units'][0].update(reason='contradiction'),
    lambda v:v['units'][0].update(reason='presentation'),
    lambda v:v['units'][0].update(fact_fragment='not in the unit'),
])
def test_negative_cannot_use_unlocated_or_inconsistent_claims(change):
    def response(payload):
        value=negative(payload);change(value);return value
    result,_=run(response)
    assert result.reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'


def test_advice_does_not_require_source_endorsement_but_fact_rejection_needs_exact_fragment():
    text='I propose weekly writing;the manager already requires it.'
    result,completion=run(text=text,kind='recommendation',source_text='Writing is discussed.')
    assert result.outcome=='supported'  # Fake judgment: not a semantic test of the second clause.
    assert 'A new proposed practice or frequency is not an existing fact' in completion.requests[0].prompt
    def response(payload):
        value=positive(payload);value['outcome']='unsupported'
        value['units'][1].update(verdict='unsupported',reason='insufficient',evidence=[],
            gap='No source identifies an existing manager requirement.',fact_fragment='the manager already requires it')
        return value
    result,_=run(response,text=text,kind='recommendation')
    assert result.reason_code=='ATTACHMENT_SEMANTIC_NOT_ENTAILED'
    def missing(payload):
        value=response(payload);value['units'][1].pop('fact_fragment');return value
    assert run(missing,text=text,kind='recommendation')[0].reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'


def test_irrelevant_proposal_is_not_misrepresented_as_a_missing_source_fact():
    result,_=run(lambda p:negative(p,'irrelevant_proposal'),kind='recommendation')
    assert result.reason_code=='ATTACHMENT_SEMANTIC_NOT_ENTAILED'
    assert run(lambda p:negative(p,'irrelevant_proposal'))[0].reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'


def test_subset_binding_and_whitespace_quote_are_not_accepted_as_source_support():
    source,claim=_claim(evidence_text='\nActual support.')
    hidden=source.evidence.items[0].model_copy(update={'evidence_id':'hidden',
        'candidate':source.evidence.items[0].candidate.model_copy(update={'content':
            source.evidence.items[0].candidate.content.model_copy(update={'text':'PRIVATE UNSELECTED SOURCE'})})})
    bundle=source.evidence.model_copy(update={'items':(*source.evidence.items,hidden)})
    completion=Completion()
    result=AttachmentSemanticEntailmentVerifier(completion).verify(claim,bundle)
    assert result.reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'  # Q1 is newline only.
    assert 'PRIVATE UNSELECTED SOURCE' not in completion.requests[0].prompt
    completion=Completion(mutate(lambda v,p:v['units'][0].update(evidence=['Q2'])))
    result=AttachmentSemanticEntailmentVerifier(completion).verify(claim,bundle)
    assert result.outcome=='supported' and result.evidence_ids==claim.evidence_ids


def test_quote_bank_restores_exact_evidence_identity_without_public_citation_changes():
    originals={'E1':'A。B','E2':'C;D\n'}
    by_evidence,bank=quote_bank(originals)
    for eid,quotes in by_evidence.items():
        assert ''.join(q['text'] for q in quotes)==originals[eid]
        for quote in quotes:
            assert bank[quote['id']]==(eid,originals[eid][quote['start']:quote['end']])


@pytest.mark.parametrize('raw', [
    '{"outcome":"supported","evidence_scope":"supplied_group"}',
    '{"outcome":"supported","evidence_scope":"supplied_group","checks":["PPPP","PPPP"]}',
    '{"outcome":"unsupported","unsupported_summary":"Missing support"}',
    '{"outcome":"supported","evidence_ids":["E1"]}',
])
def test_old_shapes_do_not_bypass_localized_unit_verification(raw):
    result,_=run(raw)
    assert result.reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'


def test_actual_41_positive_response_shape_is_rejected_not_claimed_semantically_fixed():
    path=Path(__file__).resolve().parents[4]/'docs/reports/agent-comprehensive-20261102/evidence/dsh-comparison-integrated41-1-model-wire.json'
    wire=json.loads(path.read_text(encoding='utf8'))
    for i in (3,22):
        raw=wire[i]['response']['choices'][0]['message']['content']
        assert json.loads(raw)['checks']==['PPPP','PPPP']
        assert run(raw)[0].reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'


def test_input_output_and_time_budget_do_not_add_calls_or_truncate_units():
    long=AttachmentDocumentContentV2(slot='overview',body='A。'*40)
    result,completion=run(text=long.claim_text)
    assert result.reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED'
    assert completion.requests==[]
    result,completion=run(source_text='原文材料'*3000)
    assert result.reason_code=='ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED'
    assert completion.requests==[]
    result,completion=run('x'*3000)
    assert result.reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_OUTPUT_BUDGET_EXCEEDED'
    assert len(completion.requests)==1 and completion.requests[0].max_output_tokens==512
    source,claim=_claim();now=[0]
    def late(payload):
        now[0]=30_000_000_000
        return positive(payload)
    completion=Completion(late)
    result=AttachmentSemanticEntailmentVerifier(completion,monotonic_clock_ns=lambda:now[0]).verify(claim,source.evidence)
    assert result.reason_code=='ATTACHMENT_SEMANTIC_VERIFICATION_BUDGET_EXCEEDED'
    assert len(completion.requests)==1


def test_seven_sentence_units_fit_one_budgeted_call_without_source_duplication():
    result,completion=run(text='。'.join(f'Claim {i}' for i in range(7)),source_text='Evidence;second sentence.')
    assert result.outcome=='supported' and len(completion.requests)==1
    assert len(data(completion.requests[0])['review_units'])==7
    assert completion.requests[0].max_output_tokens==512


@pytest.mark.parametrize('kind,content', [
    ('recommendation', AttachmentDocumentContentV2(slot='recommendation', audience='Reader',
        body='Proposed weekly writing practice.')),
    ('fact', AttachmentDocumentContentV2(slot='finding', title='Writing', body='Writing is discussed.')),
])
def test_proposal_and_presentation_require_a_real_relevant_quote_even_when_nonverbatim(kind,content):
    text=content.claim_text
    result,completion=run(text=text,kind=kind,source_text='Writing is discussed.')
    assert result.outcome=='supported'
    assert all('Proposed weekly' not in quote['text'] for item in data(completion.requests[0])['evidence']
               for quote in item['quotes'])
    no_quote=mutate(lambda v,p:v['units'][0].update(evidence=[]))
    assert run(no_quote,text=text,kind=kind)[0].reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'


def test_one_overview_unit_can_cite_four_original_headings():
    content=AttachmentDocumentContentV2(slot='overview',body='Four topics are represented.')
    response=mutate(lambda v,p:v['units'][0].update(evidence=['Q1','Q2','Q3','Q4']))
    result,completion=run(response,text=content.claim_text,kind='inference',source_text='First。Second。Third。Fourth。')
    assert result.outcome=='supported' and len(completion.requests)==1


@pytest.mark.parametrize('raw', [
    '{"outcome":"unsupported","outcome":"supported","units":[{"id":"U1","verdict":"supported","reason":"source_support","evidence":["Q1"]}]}',
    '{"units":[{"id":"U1","verdict":"unsupported","reason":"insufficient","evidence":[],"gap":"No support"}],"units":[{"id":"U1","verdict":"supported","reason":"source_support","evidence":["Q1"]}],"outcome":"supported"}',
    '{"outcome":"supported","units":[{"id":"U1","verdict":"unsupported","verdict":"supported","reason":"source_support","evidence":["Q1"]}]}',
    '{"outcome":"supported","outcome":"supported","units":[{"id":"U1","verdict":"supported","reason":"source_support","evidence":["Q1"]}]}',
    '{"outcome":"supported","units":NaN}',
    '{"outcome":"supported","units":1e999}',
    '[]',
    '[{"outcome":"supported","units":[]}]',
    '{"units":' + '[' * 34 + '0' + ']' * 34 + ',"outcome":"supported"}',
    '{"units":' + '[' * 950 + '0' + ']' * 950 + ',"outcome":"supported"}',
])
def test_private_verifier_strict_json_never_discards_duplicate_negative_values(raw):
    result,completion=run(raw)
    assert result.reason_code=='ATTACHMENT_SEMANTIC_VERIFIER_RESPONSE_INVALID'
    assert result.evidence_ids==() and len(completion.requests)==1


@pytest.mark.parametrize('first', ['{broken', '', RuntimeError('MODEL_OUTPUT_TRUNCATED')])
def test_protocol_repair_reuses_scope_and_deadline_then_returns_real_semantic_rejection(first):
    source, claim = _claim(text='Both suppliers were assigned individual deadlines.')
    requests = []

    class Repair:
        def complete(self, request):
            requests.append(request)
            if len(requests) == 1:
                if isinstance(first, Exception):
                    raise first
                return first
            return json.dumps({'units': [{
                'id': 'U1', 'verdict': 'unsupported', 'reason': 'insufficient',
                'evidence': [], 'gap': 'The source does not assign a deadline to each supplier.',
            }]})

    decision = AttachmentSemanticEntailmentVerifier(Repair(), repair_protocol=True).verify(
        claim, source.evidence, timeout_ms=1800,
    )
    assert decision.reason_code == 'ATTACHMENT_SEMANTIC_NOT_ENTAILED'
    assert 'deadline' in decision.unsupported_summary
    assert [request.operation for request in requests] == ['verification_reduce', 'verification_repair']
    assert 0 < requests[1].timeout_ms <= requests[0].timeout_ms <= 1800
    assert data(requests[0]) == data(requests[1])
    assert data(requests[1])['verification_date'] == source.evidence.built_at.date().isoformat()


def test_protocol_repair_never_repeats_out_of_scope_evidence_or_denied_egress():
    from app.domain.network_policy.errors import EgressPolicyDenied

    source, claim = _claim()
    attempts = []
    denied = EgressPolicyDenied('egress_source_denied')

    class Completion:
        response = None

        def complete(self, request):
            attempts.append(request)
            if self.response is None:
                raise denied
            return self.response

    completion = Completion()
    verifier = AttachmentSemanticEntailmentVerifier(completion, repair_protocol=True)
    with pytest.raises(EgressPolicyDenied) as exc:
        verifier.verify(claim, source.evidence)
    assert exc.value is denied and len(attempts) == 1
    completion.response = json.dumps({'units': [{
        'id': 'U1', 'verdict': 'supported', 'reason': 'source_support', 'evidence': ['Q999'],
    }]})
    result = verifier.verify(claim, source.evidence)
    assert result.reason_code == 'ATTACHMENT_SEMANTIC_VERIFIER_SCOPE_MISMATCH'
    assert not result.evidence_ids and len(attempts) == 2
