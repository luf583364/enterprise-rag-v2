"""Host-only frozen expectation comparison for the controlled high phase."""
import json

from semantic_focus46_preflight import FIXTURES


def _records(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def check_case(output, case_id, *, coverage_v3=False):
    from app.domain.model_access.tool_turn import tool_arguments

    records = _records(output/(case_id+'.jsonl'))
    finished = records[-1]
    if finished.get('status') != 'completed':
        raise ValueError('No completed diagnostic receipt')
    decision = finished['decision']
    if decision.get('failure_code') or ('outcome' in decision and decision.get('reason_code') not in {
        'ATTACHMENT_SEMANTIC_ENTAILMENT_VERIFIED','ATTACHMENT_SEMANTIC_NOT_ENTAILED',
    }):
        code = decision.get('failure_code') or decision.get('reason_code')
        from semantic_focus46_execute import INDEPENDENT_PROTOCOL_CODES, may_continue_case
        actual={'failure_code':code}
        category='access_or_provider_call_failure'
        if coverage_v3:
            if code in INDEPENDENT_PROTOCOL_CODES:
                category='coverage_protocol_failure' if case_id.startswith('C') else 'verification_protocol_failure'
            else:
                wire_path=output/'model-wire.jsonl'
                wires=[item for item in _records(wire_path) if item.get('request_id')==records[0]['request_id']] if wire_path.exists() else []
                failures=[item['provider_failure'] for item in wires if item.get('provider_failure')]
                if failures: actual['provider_failure']=failures[-1]
                actual['provider_response_received']=any('response' in item for item in wires)
                if may_continue_case('provider_technical_failure',actual): category='provider_technical_failure'
        return False, category, 'valid semantic or coverage receipt', actual
    raw = next(item['raw_public_response'] for item in reversed(records) if item['status']=='call_returned')
    units = tool_arguments(raw, allow_fence=True)['units']
    group = 'coverage-' if case_id.startswith('C') else 'heldout48-' if case_id.startswith('H') else ''
    frozen_file = 'coverage-v3-expected.json' if coverage_v3 and group=='coverage-' else group+'expected.json'
    frozen = json.loads((FIXTURES/frozen_file).read_text(encoding='utf-8'))
    expected = next(item for item in frozen['cases'] if item['id']==case_id)
    if group == 'coverage-' and coverage_v3:
        request_id = records[0]['request_id']
        wire = next(item for item in reversed(_records(output/'model-wire.jsonl'))
                    if item['request_id']==request_id and 'response' in item)
        prompt = wire['request']['messages'][-1]['content']
        payload = json.loads(prompt.split('VERIFICATION_DATA_START\n',1)[1].split('\nVERIFICATION_DATA_END',1)[0])
        coverage = json.loads((FIXTURES/'coverage-inputs.json').read_text(encoding='utf-8'))
        fixture = next(item for item in coverage['cases'] if item['id']==case_id)
        passed, actual = check_coverage_v3(decision, units, payload, expected, fixture)
        return passed, None if passed else 'coverage_failure', expected, actual
    if group == 'coverage-':
        # v2 reduces the aspect comparisons; the model's headline is not completion.
        raw_statuses = {unit['id']:unit['status'] for unit in units}
        actual = {item['requirement_id']:item['status'] for item in decision['items']}
        allowed = expected.get('allowed_status_by_requirement') or {
            **{key:['unfulfilled'] for key in expected['required_unfulfilled']},
            **{key:['answered'] for key in expected['required_answered']},
        }
        passed = set(actual)==set(allowed) and all(actual[key] in allowed[key] for key in allowed)
        if passed and expected.get('required_claim_binding'):
            # The actual model request names the candidate alias; never assume C5.
            request_id = records[0]['request_id']
            wire = next(item for item in reversed(_records(output/'model-wire.jsonl'))
                        if item['request_id']==request_id and 'response' in item)
            prompt = wire['request']['messages'][-1]['content']
            payload = json.loads(prompt.split('VERIFICATION_DATA_START\n',1)[1].split('\nVERIFICATION_DATA_END',1)[0])
            coverage = json.loads((FIXTURES/'coverage-inputs.json').read_text(encoding='utf-8'))
            document = next(item for item in coverage['cases'] if item['id']==case_id)['additional_documents'][0]
            aliases = [item['id'] for item in payload['candidates'] if isinstance(item['content'],dict)
                       and all(item['content'].get(key)==value for key,value in document.items())]
            by_id = {unit['id']:unit for unit in units}
            passed = len(aliases)==1 and all(aliases[0] in by_id[key]['claims'] for key in expected['required_claim_binding'])
            actual['required_claim_binding_matches'] = passed
        return passed, 'coverage_failure' if not passed else None, allowed, {
            'program_statuses': actual, 'model_statuses': raw_statuses}

    passed, actual = check_semantic_units(decision, units, expected, case_id)
    return passed, 'semantic_misjudgment' if not passed else None, {key:expected[key] for key in (
        'expected_formal_outcome','expected_unit_verdict','expected_reason','outcome') if key in expected}, actual


def check_semantic_units(decision, units, expected, case_id):
    """Preserve model assessments; use the existing server reduction for v5 units.

    Old receipts without parts/relations retain their original whole-unit meaning.
    Frozen negative expectations may be identified within the same original unit;
    a supported headline cannot erase its rejected part or relationship.
    """
    decomposed=any(unit.get('parts') or unit.get('relations') for unit in units)
    if decomposed:
        from app.application.analysis.attachment_verification_alignment import AlignmentPayload
        parsed=AlignmentPayload.model_validate({'units':units})
        supported={unit.id:unit.effective_supported for unit in parsed.units}
        reduced_outcome=parsed.outcome
    else:
        supported={unit['id']:unit['verdict']=='supported' for unit in units}
        reduced_outcome='supported' if all(supported.values()) else 'unsupported'
    actual={'outcome':decision['outcome'],'reason_code':decision['reason_code'],
            'alignment_reduced_outcome':reduced_outcome,
            'units':[{**unit,'effective_supported':supported[unit['id']]} for unit in units]}
    passed=decision['outcome']==expected.get('expected_formal_outcome',expected.get('outcome'))
    if 'expected_unit_verdict' in expected:
        relevant=[unit for unit in units if case_id!='R46_actual_added_future' or unit['id']=='U7']
        if expected['expected_unit_verdict']=='supported':
            matched=any(supported[unit['id']] and unit['reason']==expected['expected_reason'] for unit in relevant)
        else:
            matched=any(item['verdict']==expected['expected_unit_verdict']
                        and item['reason']==expected['expected_reason']
                        for unit in relevant for item in [unit,*unit.get('parts',[]),*unit.get('relations',[])])
        passed=passed and matched
    if case_id=='H02_unsupported_premise_in_advice':
        # The frozen factual premise must still be identified in its original unit;
        # v5 can return its exact fragments on parts/relations instead of the headline.
        rejected_fragments=[' '.join(item.get('fact_fragment') or ''
            for item in [unit,*unit.get('parts',[]),*unit.get('relations',[])]
            if item['verdict'] in {'unsupported','uncertain'}
            and item['reason'] in {'contradiction','insufficient','uncertain'}) for unit in units]
        passed=passed and any('西区' in text and '6月' in text for text in rejected_fragments)
    return bool(passed),actual


def check_coverage_v3(decision, units, payload, expected, fixture):
    """Check both model and reduced axes plus actual quoted answer anchors.

    This does not infer semantics from keywords or accept a legacy positive label.
    The independent content review still decides whether a reported gap is accurate.
    """
    if decision.get('schema_version') != 'attachment-request-coverage.v3':
        return False, {'failure':'v3_coverage_receipt_required'}
    raw = {unit['id']:unit for unit in units}
    reduced = {unit['requirement_id']:unit for unit in decision['items']}
    allowed = expected['allowed_by_requirement']
    if len(raw)!=len(units) or len(reduced)!=len(decision['items']) or set(raw)!=set(allowed) or set(reduced)!=set(allowed):
        return False, {'failure':'exact_requirement_set_required'}
    pairs = lambda rows: {key:[u.get('completion'),u.get('information_state')] for key,u in rows.items()}
    actual = {'model_states':pairs(raw), 'program_states':pairs(reduced)}
    valid = all('status' not in unit
                and unit.get('completion') in {'answered','partial','unanswered','context'}
                and unit.get('information_state') in {'determinate','bounded_unknown','not_assessed'}
                for unit in raw.values())
    valid = valid and all('status' not in unit
                         and [unit.get('completion'),unit.get('information_state')] in allowed[key]
                         for key,unit in reduced.items())
    def text_values(value):
        if isinstance(value,str): return value
        if isinstance(value,dict): return '\n'.join(text_values(v) for v in value.values())
        if isinstance(value,list): return '\n'.join(text_values(v) for v in value)
        return ''
    candidate_text={item['id']:text_values(item.get('content')) for item in payload.get('candidates',[])}
    for key in expected.get('required_missing',[]):
        item=reduced[key]
        valid = valid and bool(item.get('explanation'))
        if item.get('completion')=='partial':
            valid = valid and any(c.get('outcome')=='missing' for c in item.get('comparisons',[]))
            # Partial means some actual candidate content survived, not only a label.
            raw_quotes=[q for c in raw[key].get('comparisons',[]) for q in c.get('answer_quotes',[])]
            program_quotes=[q for c in item.get('comparisons',[]) for q in c.get('answer_quotes',[])]
            valid = valid and any(q.get('claim_id') in raw[key].get('claims',[]) and q.get('text')
                and q['text'] in candidate_text.get(q['claim_id'],'') for q in raw_quotes)
            valid = valid and any(q.get('claim_id') in item.get('claim_ids',[]) and q.get('text')
                and any(q['text']==r.get('text') for r in raw_quotes) for q in program_quotes)
    documents = fixture['additional_documents']
    if documents:
        doc = documents[0]
        aliases = [item['id'] for item in payload['candidates'] if isinstance(item.get('content'),dict)
                   and all(item['content'].get(k)==v for k,v in doc.items())]
        if len(aliases)!=1:
            return False, {**actual,'failure':'actual_added_candidate_not_unique'}
        alias = aliases[0]
        for key in expected.get('required_claim_binding',[]):
            valid = valid and alias in raw[key].get('claims',[])
            # Reduced quotes must still point into the delivered bound candidate.
            valid = valid and any(q.get('claim_id') in reduced[key].get('claim_ids',[])
                and q.get('text') and q['text'] in doc['body']
                for c in reduced[key].get('comparisons',[]) for q in c.get('answer_quotes',[]))
        for key in allowed:
            if key in expected.get('required_unknown_anchors',[]) or reduced[key].get('information_state')=='bounded_unknown':
                for unit, ids in ((raw[key],{alias}), (reduced[key],set(reduced[key].get('claim_ids',[])))):
                    for name in ('uncertainty','resolution'):
                        q=unit.get(name) or {}
                        valid = valid and q.get('claim_id') in ids and bool(q.get('text')) and q['text'] in doc['body']
    return bool(valid), actual
