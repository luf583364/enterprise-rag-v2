"""Private, pure alignment for one Analysis verification call; never grants semantic truth."""
from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.application.attachment_semantic_prompt_ids import EvidencePromptScopeError
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.query_routing.query_envelope import ContractModel


def segments(text: str, *, split_chinese_commas: bool = False):
    """Exact Python character offsets; no ASCII-dot split, stripping or dropped delimiter."""
    start = 0
    delimiters = r'[，。；;\r\n]+' if split_chinese_commas else r'[。；;\r\n]+'
    for match in re.finditer(delimiters, text):
        end = match.end()
        yield start, end, text[start:end]
        start = end
    if start < len(text):
        yield start, len(text), text[start:]


def review_units(content, raw_text: str, statement_kind: str) -> list[dict]:
    fields = []
    first_action_end = (next(segments(content.body))[1]
        if isinstance(content, AttachmentDocumentContentV2) and content.slot == 'recommendation'
        and statement_kind == 'recommendation' else None)
    def add(path, text, presentation=False, position='content'):
        if text:
            fields.append((path, text, presentation, position))
    if isinstance(content, AttachmentDocumentContentV2):
        add('claim.content.title', content.title, True)
        add('claim.content.body', content.body)
        for index, item in enumerate(content.items):
            add(f'claim.content.items[{index}].text', item.text)
            for child, text in enumerate(item.children):
                add(f'claim.content.items[{index}].children[{child}]', text)
        add('claim.content.note', content.note)
        add('claim.content.audience', content.audience, position='audience')
    elif isinstance(content, AttachmentRecordSetV1):
        add('claim.content.title', content.title, True)
        for column, label in enumerate(content.columns):
            add(f'claim.content.columns[{column}]', label, True)
        for row, cells in enumerate(content.rows):
            for column, text in enumerate(cells):
                position = ('supplementary_advice' if column in content.supplementary_columns else
                            'preserved_cell' if content.supplementary_columns else 'record_cell')
                add(f'claim.content.rows[{row}][{column}]', text, position=position)
    else:
        add('claim.text', raw_text)
    result = []
    for path, text, presentation, position in fields:
        # This is structural task metadata, not a classification inferred from
        # cell wording. Preserved cells can themselves contain prior advice.
        role = ('source_fact' if statement_kind == 'fact' else
                'supplementary_advice' if position == 'supplementary_advice' else
                'preserved_content' if position == 'preserved_cell' else
                'proposal_with_embedded_facts' if statement_kind == 'recommendation' else
                'inference_with_embedded_facts')
        # Candidate clauses get separate verdicts, while full canonical content
        # and row associations remain available. Source Q sentences stay whole.
        for start, end, part in segments(text, split_chinese_commas=True):
            # Only standalone display labels carry no assertion about the source.
            neutral_label = first_action_end is not None and (
                position == 'audience' and text.strip().casefold() in {'读者', 'reader', 'readers'}
                or path == 'claim.content.body' and end == len(text)
                and part.strip().casefold() in {'（补充建议）', '(补充建议)', '(supplementary recommendation)'}
            )
            unit_role = ('embedded_factual_context'
                if first_action_end is not None and path == 'claim.content.body' and start >= first_action_end
                else role)
            result.append({'id': f'U{len(result)+1}', 'path': path, 'start': start, 'end': end,
                           'text': part, 'presentation_allowed': presentation or neutral_label, 'position': position,
                           'review_role': unit_role, **({'neutral_label': True} if neutral_label else {})})
    return result


def quote_bank(texts: dict[str, str]) -> tuple[dict[str, list[dict]], dict[str, tuple[str, str]]]:
    """Each private Q restores one exact segment of an already-selected E; not a citation registry."""
    by_evidence, bank = {}, {}
    for evidence_id, text in texts.items():
        quotes = []
        for start, end, part in segments(text):
            quote_id = f'Q{len(bank)+1}'
            quotes.append({'id': quote_id, 'start': start, 'end': end, 'text': part})
            bank[quote_id] = (evidence_id, part)
        by_evidence[evidence_id] = quotes
    return by_evidence, bank


_Text = Annotated[str, Field(strict=True, min_length=1)]
_FREQUENCY = {
    'typical': re.compile(r'往往|通常|常常|经常|时常|\b(?:often|usually|frequently|typically)\b', re.I),
    'occasional': re.compile(r'有时|偶尔|\b(?:sometimes|occasionally)\b', re.I),
    'rare': re.compile(r'很少|极少|\b(?:rarely|seldom)\b', re.I),
}


def _same_local_fact(candidate: str, source: str) -> bool:
    # Two anchors: a shared subject prefix and a distinct shared predicate fragment.
    def tokens(text):
        for pattern in _FREQUENCY.values():
            text = pattern.sub('', text)
        return re.findall(r'[a-z]+|[\u4e00-\u9fff]', text.casefold().replace('的', ''))

    left, right = tokens(candidate), tokens(source)
    size = 0
    for a, b in zip(left, right):
        if a != b:
            break
        size += 1
    if size >= 4 and all('\u4e00' <= value <= '\u9fff' for value in left[:4]):
        if left == right:
            return size >= 6
        left_pairs = set(zip(left[size:], left[size+1:]))
        right_pairs = set(zip(right[size:], right[size+1:]))
        return bool(left_pairs & right_pairs)
    return (size >= 2 and all(word.isascii() for word in left[:2])
            and (left == right and size >= 3
                 or any(len(word) >= 4 for word in set(left[size:]) & set(right[size:]))))


def _lost_frequency(unit: dict, previous: dict | None, quote: str) -> str | None:
    text = unit['text']
    matches = [clause for _, _, clause in segments(quote, split_chinese_commas=True)
               if _same_local_fact(text, clause)]
    if len(matches) != 1:
        return None  # Scope is ambiguous; leave it to semantic review.
    if previous and previous['path'] == unit['path'] and previous['end'] == unit['start']:
        prefix = previous['text'].strip(' ，,').removesuffix('情况下').strip()
        if any(pattern.fullmatch(prefix) for pattern in _FREQUENCY.values()):
            text = prefix + ' ' + text
    for pattern in _FREQUENCY.values():
        marker = pattern.search(matches[0])
        if marker and not pattern.search(text):
            return f'该表述未保留引文的频率限定“{marker.group()}”；请保留同等限定，或引用相应原文。'
    return None


ALIGNMENT_PROTOCOL_VERSION = 'attachment-alignment.v5'
RELATION_ASPECTS = frozenset({'action_object', 'time_scope', 'polarity_condition'})


class _Assessment(ContractModel):
    verdict: Literal['supported', 'unsupported', 'uncertain']
    reason: Literal['source_support', 'justified_inference', 'proposal', 'presentation',
                    'contradiction', 'insufficient', 'uncertain', 'irrelevant_proposal']
    evidence: tuple[_Text, ...] = Field(max_length=256)
    fact_fragment: Annotated[str, Field(strict=True, min_length=1, max_length=1200)] | None = None
    gap: _Text | None = None


class _PartDecision(_Assessment):
    fragment: _Text


class _RelationDecision(_Assessment):
    relation: Literal['action_object', 'time_scope', 'polarity_condition']
    verdict: Literal['supported', 'unsupported', 'uncertain', 'not_applicable']
    reason: Literal['source_support', 'justified_inference', 'proposal', 'presentation',
                    'contradiction', 'insufficient', 'uncertain', 'irrelevant_proposal', 'not_applicable']


class _UnitDecision(_Assessment):
    id: _Text
    parts: tuple[_PartDecision, ...] = ()
    relations: tuple[_RelationDecision, ...] = ()

    @property
    def effective_supported(self):
        return (self.verdict == 'supported'
                and all(part.verdict == 'supported' for part in self.parts)
                and all(relation.verdict in {'supported', 'not_applicable'} for relation in self.relations))


class AlignmentPayload(ContractModel):
    # Aggregate is a server projection, not a second independent model verdict.
    # Existing explicit aggregates remain accepted only when they agree below.
    outcome: Literal['supported', 'unsupported'] | None = None
    units: tuple[_UnitDecision, ...] = Field(min_length=1)

    @model_validator(mode='before')
    @classmethod
    def _legacy_aggregate(cls, value):
        if isinstance(value, dict):
            if 'aggregate_outcome' in value:
                if 'outcome' in value:
                    raise ValueError('only one explicit aggregate is allowed')
                value = {**value, 'outcome': value['aggregate_outcome']}
                del value['aggregate_outcome']
            if 'outcome' in value and value['outcome'] is None:
                raise ValueError('an explicit aggregate cannot be null')
        return value

    @model_validator(mode='after')
    def _derive_aggregate(self):
        derived = ('supported' if all(unit.effective_supported for unit in self.units)
                   else 'unsupported')
        if self.outcome is not None and self.outcome != derived and not (
                self.outcome == 'supported' and all(unit.verdict == 'supported' for unit in self.units)
                and derived == 'unsupported'):
            raise ValueError('aggregate outcome contradicts individual unit verdicts')
        object.__setattr__(self, 'outcome', derived)
        return self


class AlignmentProtocolError(ValueError):
    """A fixed server validation message safe to pass to protocol repair."""


def validate_alignment(payload: AlignmentPayload, units: list[dict], bank: dict[str, tuple[str, str]],
                       statement_kind: str) -> str | None:
    """Validate receipt structure, then check a directly aligned frequency boundary."""
    expected = {unit['id']: unit for unit in units}
    # Scope faults never enter protocol repair, even alongside malformed proofs.
    for decision in payload.units:
        for assessment in (decision, *decision.parts, *decision.relations):
            if any(quote_id not in bank for quote_id in assessment.evidence):
                raise EvidencePromptScopeError('quote outside the supplied Evidence group')
    protocol_errors = []
    ids = [decision.id for decision in payload.units]
    if len(ids) != len(set(ids)) or set(ids) != set(expected):
        protocol_errors.append('unit decisions must cover each server-selected unit exactly once')
    failures = []
    scope_gap = None
    predecessors = {current['id']: prior for prior, current in zip(units, units[1:])}
    assessments = []
    for decision in payload.units:
        unit = expected.get(decision.id)
        if unit is None:
            continue
        if decision.verdict == 'supported' or decision.parts or decision.relations:
            if not decision.parts or ''.join(part.fragment for part in decision.parts) != unit['text']:
                protocol_errors.append(f"units[{decision.id}].parts must cover its exact text in order without gaps or overlap")
            if (len(decision.relations) != len(RELATION_ASPECTS)
                    or {item.relation for item in decision.relations} != RELATION_ASPECTS):
                protocol_errors.append(f"units[{decision.id}].relations must assess every relation exactly once")
        assessments.append((decision, unit, None))
        assessments.extend((part, {**unit, 'text': part.fragment}, f"{decision.id}.parts[{index}]")
                           for index, part in enumerate(decision.parts))
        for relation in decision.relations:
            location = f"{decision.id}.relations[{relation.relation}]"
            if relation.verdict == 'not_applicable':
                if relation.reason != 'not_applicable' or not relation.gap or not relation.gap.strip() or relation.evidence:
                    protocol_errors.append(f'{location}: not_applicable needs a reason and no source assertion')
                if relation.fact_fragment:
                    protocol_errors.append(f'{location}: not_applicable cannot assert a fact fragment')
            else:
                assessments.append((relation, unit, location))
    for decision, unit, location in assessments:
        errors = []
        if len(set(decision.evidence)) != len(decision.evidence):
            errors.append('duplicate quote references')
        for quote_id in decision.evidence:
            if not bank[quote_id][1].strip():
                errors.append('quoted source must be nonempty text')
        if decision.fact_fragment is not None and (
            not decision.fact_fragment.strip() or decision.fact_fragment not in unit['text']
        ):
            errors.append('fact_fragment must be an exact nonempty substring of its unit')
        if decision.verdict == 'supported':
            if not decision.evidence and not (unit.get('neutral_label') and decision.reason == 'presentation'):
                errors.append('evidence: every positive unit requires a selected quote for support or relevant premise')
            if decision.gap is not None:
                errors.append('positive unit cannot carry a rejection gap')
            if decision.reason == 'presentation':
                if not unit['presentation_allowed']:
                    errors.append('body, item, audience and cell text cannot bypass review as presentation')
            elif decision.reason == 'proposal':
                if statement_kind != 'recommendation':
                    errors.append('only recommendations may be accepted as new proposals')
                if unit.get('review_role') == 'embedded_factual_context':
                    errors.append('subsequent recommendation explanations require embedded-fact review')
            elif decision.reason in {'source_support', 'justified_inference'}:
                if decision.reason == 'justified_inference' and statement_kind == 'fact':
                    errors.append('a factual candidate cannot be reclassified as inference')
                if (location is None and scope_gap is None and statement_kind == 'fact' and decision.reason == 'source_support'
                        and len(decision.evidence) == 1 and not unit['presentation_allowed']):
                    scope_gap = _lost_frequency(unit, predecessors.get(unit['id']), bank[decision.evidence[0]][1])
            else:
                errors.append('positive verdict conflicts with its reason')
        else:
            if decision.gap is None or not decision.gap.strip():
                errors.append('a negative unit requires a specific gap or mismatch')
            if decision.verdict == 'uncertain':
                if decision.reason != 'uncertain':
                    errors.append('uncertain verdict requires uncertain reason')
            elif decision.reason not in {'contradiction', 'insufficient', 'irrelevant_proposal'}:
                errors.append('negative verdict conflicts with its reason')
            if decision.reason == 'contradiction' and not decision.evidence:
                errors.append('contradiction requires a selected source quote')
            if decision.reason == 'irrelevant_proposal' and statement_kind != 'recommendation':
                errors.append('only recommendations can be irrelevant proposals')
            if statement_kind == 'recommendation' and decision.reason != 'irrelevant_proposal' and not decision.fact_fragment:
                errors.append('rejecting embedded facts in advice requires an exact fact_fragment')
            if decision.gap:
                failures.append(f'{location}: {decision.gap}' if location else decision.gap)
        where = location or f"units[{decision.id}] ({unit['path']})"
        protocol_errors.extend(f'{where}: {error}' for error in errors)
    if protocol_errors:
        raise AlignmentProtocolError('\n'.join(dict.fromkeys(protocol_errors)))
    if (payload.outcome == 'supported') != (not failures):
        raise AlignmentProtocolError('aggregate outcome contradicts individual unit verdicts')
    # Each gap is already bounded by the completion budget. Preserve complete,
    # distinct feedback instead of cutting a condition or dropping later gaps.
    return '\n'.join(dict.fromkeys(gap.strip() for gap in [*failures, scope_gap] if gap)) or None


def minimum_response(units: list[dict], statement_kind: str) -> str:
    """A lower-bound protocol size, not a promise that the actual output fits."""
    values = []
    for unit in units:
        reason = ('presentation' if unit['presentation_allowed'] else
                  'proposal' if statement_kind == 'recommendation'
                  and unit.get('review_role') != 'embedded_factual_context' else 'source_support')
        assessment = {'evidence': ['Q1'], 'reason': reason, 'verdict': 'supported'}
        values.append({'id': unit['id'], **assessment,
            'parts': [{'fragment': unit['text'], **assessment}],
            'relations': [{'relation': relation, **assessment} for relation in sorted(RELATION_ASPECTS)]})
    return json.dumps({'units': values}, separators=(',', ':'))


ALIGNMENT_INSTRUCTIONS = (
    "The server supplies review_units: fixed id, display path, exact start/end character offsets and text. "
    "These delimiter-based units are not guaranteed atomic assertions: check every clause and its full "
    "claim/row/column association. The server's review_role is derived only from candidate kind and typed "
    "column position: source_fact cannot be accepted as a new proposal; supplementary_advice is an "
    "explicitly proposed column; preserved_content retains its existing fact/advice classification and "
    "is not automatically factual or pre-approved. Other recommendation and inference units still require "
    "embedded-fact review. In a typed single-action recommendation, only the first sentence or semicolon "
    "segment may use proposal, including its comma-separated units. Subsequent explanation units marked "
    "embedded_factual_context cannot use proposal: verify their existing facts or justified context. "
    "Evidence quotes are a lossless segmentation of each supplied E text; "
    "Q IDs refer only to those exact excerpts. Reading a Q citation proves neither entailment nor truth. "
    "A paraphrase can use different words when the meaning is preserved. Compare frequency, degree, "
    "polarity, applicability, and time separately where they affect meaning. A topical match or a quote "
    "supporting a different relation, population, condition, or time is not support for this assertion. "
    "Check every member of a list, including examples and alternatives in parentheses. Support for one "
    "member does not transfer to another member or to a different time. "
    "Use uncertain when the evidence leaves a material distinction unresolved and name that distinction. "
    "Use the server's verification_date to distinguish past dates from upcoming dates. It does not "
    "establish renewals, implementation, current service status, or information absent from the selected source. "
    'Return exactly {"units":[...]}: the server derives the overall outcome from all unit decisions. '
    "Protocol attachment-alignment.v5: every supported unit also requires parts and relations. "
    "parts is an ordered list of {fragment,evidence,reason,verdict,gap?,fact_fragment?}; concatenate the "
    "exact consecutive fragments to reproduce this unit's text with no omitted or repeated characters. "
    "Separate independently asserted list members, alternatives and qualifications, checking each one's "
    "source support. Punctuation remains in the adjacent fragment; legal paraphrase need not copy source wording. "
    "relations has exactly action_object, time_scope, polarity_condition, each with relation,evidence,reason,verdict "
    "and optional gap/fact_fragment. Check the asserted relationship in the full claim, not the mere occurrence "
    "of its words. For a genuinely absent relation only, use verdict and reason not_applicable, evidence [], "
    "and a gap explaining why it is absent. Dates and restrictive conditions are not absent merely because "
    "this unit is a noun phrase or list item. Negative/uncertain parts or relations make the entire claim "
    "unsupported even when the enclosing unit is marked supported. A whole negative/uncertain unit needs "
    "only its existing concise rejection, without parts or relations. A new proposal still checks every "
    "embedded factual premise; assigning proposal to its parts does not exempt a claimed past event. "
    "Every unit ID must occur exactly once, including negative "
    "reviews; do not return checks, evidence_scope, evidence_ids or an unlocated summary. Determine and "
    "output the selected evidence for each unit before its reason and verdict. Each unit is "
    "{id,evidence,reason,verdict}, where evidence contains unique Q IDs within the supplied bank and output budget "
    "(at most the existing 256-reference bound). Optional fact_fragment and gap "
    "are concise diagnostics, never hidden reasoning. Preserve the decisive condition or scope in each gap. "
    "Do not repeat fact_fragment for a positive unit; "
    "its server-supplied text is already identified by id. Verdict is supported, unsupported or uncertain. "
    "Positive reasons: source_support (requires Q), justified_inference (requires Q; not for fact claims), "
    "proposal (recommendations only; genuinely new relevant non-conflicting actions need not already "
    "appear in the source), or presentation (only presentation_allowed units; substantive facts in "
    "those labels still require support). Only server-marked neutral_label units may use presentation "
    "with an empty evidence array. Otherwise every positive unit requires at least one Q. For presentation "
    "and proposal the quote binds the relevant topic or advice premise, "
    "not prior endorsement of the new label, proposed action or frequency. All embedded facts in proposals "
    "and preserved cells still need checking; no original source label is waived by a new advice column. "
    "Negative reasons: contradiction (requires Q and gap), insufficient (gap required; Q may be empty), "
    "irrelevant_proposal (recommendations only, specific gap required), or uncertain (uncertain verdict "
    "and gap required). For advice rejected on embedded facts, contradiction/insufficient/uncertain "
    "also requires fact_fragment copied exactly from that unit identifying the existing fact asserted. "
    "A new proposed practice or frequency is not an existing fact, and its absence from source is not "
    "grounds for rejection. State the specific missing support or difference in gap; do not invent a quote "
    "to justify insufficient evidence. A positive unit has no gap. Do not omit "
    "units to fit output, change source scope, output Markdown or provide thought processes. "
)
