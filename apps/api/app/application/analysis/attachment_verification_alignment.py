"""Private, pure alignment for one Analysis verification call; never grants semantic truth."""

from __future__ import annotations

import json
import logging
import re
from typing import Annotated, Literal

from pydantic import Field, model_validator

from app.application.analysis.attachment_semantic_prompt_ids import EvidencePromptScopeError
from app.domain.agent_run.attachment_document_proposal import AttachmentRecordSetV1
from app.domain.agent_run.attachment_document_template import AttachmentDocumentContentV2
from app.domain.query_routing.query_envelope import ContractModel


_CLAUSE_COMMA = "，"
_LEADING_CONNECTIVES = frozenset({"另外，", "此外，", "同时，", "其中，", "不过，", "因此，"})


def segments(text: str, *, split_chinese_commas: bool = False):
    """Exact Python character offsets; no ASCII-dot split, stripping or dropped delimiter."""
    start = 0
    delimiters = rf"[{_CLAUSE_COMMA if split_chinese_commas else ''}。；;\r\n]+"
    for match in re.finditer(delimiters, text):
        end = match.end()
        yield start, end, text[start:end]
        start = end
    if start < len(text):
        yield start, len(text), text[start:]


def review_units(content, raw_text: str, statement_kind: str) -> list[dict]:
    fields = []
    typed_recommendation = (
        isinstance(content, AttachmentDocumentContentV2)
        and content.slot == "recommendation"
        and statement_kind == "recommendation"
    )

    def add(path, text, presentation=False, position="content"):
        if text:
            fields.append((path, text, presentation, position))

    if isinstance(content, AttachmentDocumentContentV2):
        add("claim.content.title", content.title, True)
        add("claim.content.body", content.body)
        for index, item in enumerate(content.items):
            add(f"claim.content.items[{index}].text", item.text)
            for child, text in enumerate(item.children):
                add(f"claim.content.items[{index}].children[{child}]", text)
        add("claim.content.note", content.note)
        add("claim.content.audience", content.audience, position="audience")
    elif isinstance(content, AttachmentRecordSetV1):
        add("claim.content.title", content.title, True)
        for column, label in enumerate(content.columns):
            add(
                f"claim.content.columns[{column}]",
                label,
                True,
                position="provenance_heading"
                if column == content.source_type_column
                else "content",
            )
        for row, cells in enumerate(content.rows):
            for column, text in enumerate(cells):
                position = (
                    "row_provenance"
                    if column == content.source_type_column
                    else "supplementary_advice"
                    if column in content.supplementary_columns
                    else "preserved_cell"
                    if content.supplementary_columns
                    else "record_cell"
                )
                add(f"claim.content.rows[{row}][{column}]", text, position=position)
    else:
        add("claim.text", raw_text)
    result = []
    for path, text, presentation, position in fields:
        # This is structural task metadata, not a classification inferred from
        # cell wording. Preserved cells can themselves contain prior advice.
        role = (
            "row_provenance"
            if position in {"provenance_heading", "row_provenance"}
            else "presentation_with_embedded_facts"
            if presentation
            else "source_fact"
            if statement_kind == "fact"
            else "supplementary_advice"
            if position == "supplementary_advice"
            else "preserved_content"
            if position == "preserved_cell"
            else "proposal_with_embedded_facts"
            if statement_kind == "recommendation"
            else "inference_with_embedded_facts"
        )
        # Candidate clauses get separate verdicts, while full canonical content
        # and row associations remain available. Source Q sentences stay whole.
        # The typed recipient is one bounded field; separating a qualification
        # from its target at a comma would lose that relationship. Its existing
        # parts receipt still covers each designation and factual qualification.
        field_segments = (
            ((0, len(text), text),)
            if typed_recommendation and position == "audience"
            else segments(text, split_chinese_commas=True)
        )
        pending_start = None
        for start, end, part in field_segments:
            # Keep a connective with its assertion; no text or factual check is omitted.
            if part.strip() in _LEADING_CONNECTIVES and end < len(text):
                pending_start = start if pending_start is None else pending_start
                continue
            if pending_start is not None:
                start, part = pending_start, text[pending_start:end]
                pending_start = None
            # Only standalone display labels carry no assertion about the source.
            neutral_label = typed_recommendation and (
                path == "claim.content.body"
                and end == len(text)
                and part.strip().casefold()
                in {"（补充建议）", "(补充建议)", "(supplementary recommendation)"}
            )
            result.append(
                {
                    "id": f"U{len(result) + 1}",
                    "path": path,
                    "start": start,
                    "end": end,
                    "text": part,
                    "presentation_allowed": presentation or neutral_label,
                    "position": position,
                    "review_role": (
                        "proposed_recipient_with_embedded_facts"
                        if typed_recommendation and position == "audience"
                        else role
                    ),
                    **({"neutral_label": True} if neutral_label else {}),
                }
            )
    if isinstance(content, AttachmentDocumentContentV2):
        # Preserve heading scope when clauses are reviewed separately.
        for unit in result:
            path = unit["path"]
            parents = [] if path == "claim.content.title" else ["claim.content.title"]
            if ".children[" in path:
                parents.append(path.split(".children[", 1)[0] + ".text")
            unit["governing_unit_ids"] = [item["id"] for item in result if item["path"] in parents]
    if typed_recommendation:
        action_ids = [unit["id"] for unit in result if unit["path"] == "claim.content.body"]
        for unit in result:
            if unit["position"] == "audience":
                unit["proposed_action_unit_ids"] = action_ids
    return result


def quote_bank(texts: dict[str, str]) -> tuple[dict[str, list[dict]], dict[str, tuple[str, str]]]:
    """Each private Q restores one exact segment of an already-selected E; not a citation registry."""
    by_evidence, bank = {}, {}
    for evidence_id, text in texts.items():
        quotes = []
        for start, end, part in segments(text):
            quote_id = f"Q{len(bank) + 1}"
            quotes.append({"id": quote_id, "start": start, "end": end, "text": part})
            bank[quote_id] = (evidence_id, part)
        by_evidence[evidence_id] = quotes
    return by_evidence, bank


_Text = Annotated[str, Field(strict=True, min_length=1)]
_FREQUENCY = {
    "typical": re.compile(
        r"往往|通常|常常|经常|时常|\b(?:often|usually|frequently|typically)\b", re.I
    ),
    "occasional": re.compile(r"有时|偶尔|\b(?:sometimes|occasionally)\b", re.I),
    "rare": re.compile(r"很少|极少|\b(?:rarely|seldom)\b", re.I),
}
_RECORD_ABSENCE = re.compile(
    r"无(?!法|从)[^。；，,|]{0,32}(?:登记|记录|记载)"
    r"|(?:尚未|未|没有)(?:见|发现|查到)?[^。；，,|]{0,16}(?:登记|记录|记载)"
    r"|\b(?:no|not)\s+[^.;,|]{0,48}\b(?:records?|recorded|registrations?|registered|logged)\b",
    re.I,
)
_EXPLICIT_EMPTY_RECORD_FIELD = re.compile(r"(?P<field>[^:：]+)[:：]\s*(?:无|未填写|none)", re.I)
_RECORD_ABSENCE_WORDS = re.compile(
    r"^(?:无|尚未|未|没有)(?:见|发现|查到)?|登记|记录|记载"
    r"|\b(?:no|not|records?|recorded|registrations?|registered|logged)\b",
    re.I,
)


_RECORD_SCOPE = (
    r"(?:本文|原文|[该本]表|(?:该|本|现有)?(?:登记)?(?:快照|登记表|记录|台账|文档|文件|材料))"
)
_RECORD_SCOPE_PREFIX = re.compile(
    rf"^(?:按|根据|依据|据|在)?{_RECORD_SCOPE}(?:中|内|所示)?[，,\s]*"
)
_RECORD_SCOPE_SUFFIX = re.compile(rf"\s*[（(](?:按|根据|依据|据){_RECORD_SCOPE}(?:为准)?[）)]$")
_NEGATIVE_RECORD_VALUE = re.compile(r"^(?:无(?!法|从|需|须|效|论)|没有)")
_SOURCE_OMISSION = re.compile(
    r"(?:尚未|并未|未|没有)(?:为[^。；，,|]{1,24}?)?(?:另行?|单独)?"
    r"(?P<verb>见到?|发现|查到|找到|列[出明示]?|提及|注明|说明|载明|提供|给出|登记|记录|记载)"
    r"(?![入为作进])\s*(?P<field>[^。；，,|]+)"
)
_EVIDENCE_UNKNOWN = re.compile(r"无法(?:确认|判断|得知)|不能(?:据此)?(?:确认|判断|认定)|尚不明确")
_PART_SEPARATOR = re.compile(r"[：:，,、；;。]+")


def _unsupported_record_absence(unit: dict, quotes: list[str]) -> str | None:
    scoped_text = unit["text"].strip(" 。；，,.;")
    if unit["path"] == "claim.content.title":
        scoped_text = re.split(r"[：:]", scoped_text, maxsplit=1)[-1].strip()
    text = _RECORD_SCOPE_SUFFIX.sub("", _RECORD_SCOPE_PREFIX.sub("", scoped_text))
    record_cell = unit.get("position") == "record_cell"
    reported_absence = (
        _RECORD_ABSENCE.search(text)
        if text != scoped_text or record_cell
        else _RECORD_ABSENCE.match(text)
    )
    record_absence = reported_absence and not _EVIDENCE_UNKNOWN.search(
        text[: reported_absence.start()]
    )
    if (
        record_absence
        and re.search(r"(?:不得|不能|不应|禁止)(?:把|将)\s*$", text[: reported_absence.start()])
        and re.match(r"\s*(?:等同于|视为|当作|认定为)", text[reported_absence.end() :])
    ):
        record_absence = False  # A prohibited inference does not assert its premise occurred.
    scoped_negative = text != scoped_text and _NEGATIVE_RECORD_VALUE.match(text) is not None
    omission = _SOURCE_OMISSION.search(text)
    source_omission = omission and not _EVIDENCE_UNKNOWN.search(text[: omission.start()])
    if (
        source_omission
        and re.search(r"(?:不得|不能|不应|禁止)(?:把|将)\s*$", text[: omission.start()])
        and re.search(r"等同于|视为|当作|认定为", omission["field"])
    ):
        source_omission = False
    if not record_absence and not scoped_negative and not source_omission:
        return None
    topic = _RECORD_ABSENCE_WORDS.sub("", text).strip(" 的。；，,.;").casefold()
    modifier, separator, field = text.rpartition("的")
    boundary = r"(?=$|[\s|。；;，,])"
    # Retain a field explicitly named under the same negative predicate and qualifier.
    conjoined = (
        (
            re.escape(modifier + separator)
            + r"[^。；，,|或和与及、]{1,16}[或和与及、]"
            + re.escape(field)
            + boundary
        )
        if separator and field
        else None
    )
    if source_omission:

        def fields(value):
            return {
                part.strip().removeprefix("任何")
                for part in re.split(r"[、和或与及（）()]", value)
                if part.strip()
            }

        requested_fields = fields(omission["field"])
        stated_fields = {
            field
            for quote in quotes
            for stated in _SOURCE_OMISSION.finditer(quote)
            for field in fields(stated["field"])
        }
        if requested_fields and requested_fields <= stated_fields:
            return None  # The semantic receipt still checks each subject and time association.
    bare_record_status = (
        record_cell
        and text == scoped_text
        and source_omission
        and omission.start() == 0
        and omission["verb"] in {"登记", "记录", "记载"}
    )
    for quote in quotes:
        if (
            re.search(re.escape(text) + boundary, quote)
            or conjoined
            and re.search(conjoined, quote)
        ):
            return None
        if record_absence and topic:
            for clause in re.split(r"[。；;，,|\r\n]+", quote):
                clause = clause.strip()
                if (
                    not source_omission
                    and topic in clause.casefold()
                    and _RECORD_ABSENCE.search(clause)
                ):
                    return None
                empty = _EXPLICIT_EMPTY_RECORD_FIELD.fullmatch(clause)
                if (
                    empty
                    and (not source_omission or bare_record_status)
                    and empty["field"].strip().casefold() in (topic, topic + "栏", topic + "字段")
                ):
                    return None  # The semantic receipt still checks subject and time.
    return (
        f"{unit['path']} ({unit['id']}): 拒绝片段 {json.dumps(unit['text'], ensure_ascii=False)}；"
        "所选引文不能证明这一缺项断言。请删除该断言，保留已核验的事实和时点，"
        "明确说明依据所读材料无法确认用户所问的哪个字段及其时点。"
    )


def _same_local_fact(candidate: str, source: str) -> bool:
    # Two anchors: a shared subject prefix and a distinct shared predicate fragment.
    def tokens(text):
        for pattern in _FREQUENCY.values():
            text = pattern.sub("", text)
        return re.findall(r"[a-z]+|[\u4e00-\u9fff]", text.casefold().replace("的", ""))

    left, right = tokens(candidate), tokens(source)
    size = 0
    for a, b in zip(left, right):
        if a != b:
            break
        size += 1
    if size >= 4 and all("\u4e00" <= value <= "\u9fff" for value in left[:4]):
        if left == right:
            return size >= 6
        left_pairs = set(zip(left[size:], left[size + 1 :]))
        right_pairs = set(zip(right[size:], right[size + 1 :]))
        return bool(left_pairs & right_pairs)
    return (
        size >= 2
        and all(word.isascii() for word in left[:2])
        and (
            left == right
            and size >= 3
            or any(len(word) >= 4 for word in set(left[size:]) & set(right[size:]))
        )
    )


def _lost_frequency(unit: dict, previous: dict | None, quote: str) -> str | None:
    text = unit["text"]
    matches = [
        clause
        for _, _, clause in segments(quote, split_chinese_commas=True)
        if _same_local_fact(text, clause)
    ]
    if len(matches) != 1:
        return None  # Scope is ambiguous; leave it to semantic review.
    if previous and previous["path"] == unit["path"] and previous["end"] == unit["start"]:
        prefix = previous["text"].strip(" ，,").removesuffix("情况下").strip()
        if any(pattern.fullmatch(prefix) for pattern in _FREQUENCY.values()):
            text = prefix + " " + text
    for pattern in _FREQUENCY.values():
        marker = pattern.search(matches[0])
        if marker and not pattern.search(text):
            return f"该表述未保留引文的频率限定“{marker.group()}”；请保留同等限定，或引用相应原文。"
    return None


ALIGNMENT_PROTOCOL_VERSION = "attachment-alignment.v5.4"
RELATION_ASPECTS = frozenset({"action_object", "time_scope", "polarity_condition"})


class _Assessment(ContractModel):
    verdict: Literal["supported", "unsupported", "uncertain"]
    reason: Literal[
        "source_support",
        "justified_inference",
        "proposal",
        "presentation",
        "contradiction",
        "insufficient",
        "uncertain",
        "irrelevant_proposal",
    ]
    evidence: tuple[_Text, ...] = Field(max_length=256)
    fact_fragment: Annotated[str, Field(strict=True, min_length=1, max_length=1200)] | None = None
    gap: _Text | None = None

    @model_validator(mode="before")
    @classmethod
    def _uncertain_gap(cls, value):
        # An explicitly uncertain decision with a specific insufficiency is a
        # negative semantic finding. It still needs every original scope/quote check.
        if (
            isinstance(value, dict)
            and value.get("verdict") == "uncertain"
            and value.get("reason") == "insufficient"
            and isinstance(value.get("gap"), str)
            and value["gap"].strip()
        ):
            return {**value, "reason": "uncertain"}
        return value


class _PartDecision(_Assessment):
    fragment: _Text
    part_role: Literal["proposed_recipient", "asserted_fact"] | None = None


class _RelationDecision(_Assessment):
    relation: Literal["action_object", "time_scope", "polarity_condition"]
    verdict: Literal["supported", "unsupported", "uncertain", "not_applicable"]
    reason: Literal[
        "source_support",
        "justified_inference",
        "proposal",
        "presentation",
        "contradiction",
        "insufficient",
        "uncertain",
        "irrelevant_proposal",
        "not_applicable",
    ]


class _UnitDecision(_Assessment):
    id: _Text
    parts: tuple[_PartDecision, ...] = ()
    relations: tuple[_RelationDecision, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _attach_separator_parts(cls, value):
        if not isinstance(value, dict) or not isinstance(value.get("parts"), list):
            return value
        parts = []
        for part in value["parts"]:
            if (
                parts
                and isinstance(parts[-1], dict)
                and isinstance(parts[-1].get("fragment"), str)
                and isinstance(part, dict)
                and isinstance(part.get("fragment"), str)
                and _PART_SEPARATOR.fullmatch(part["fragment"])
                and part.get("verdict") == part.get("reason") == "not_applicable"
                and part.get("evidence") == []
                and part.keys() <= {"fragment", "verdict", "reason", "evidence", "gap"}
            ):
                # Keep the exact characters attached to the preceding assessment.
                parts[-1] = {**parts[-1], "fragment": parts[-1]["fragment"] + part["fragment"]}
            else:
                parts.append(part)
        return {**value, "parts": parts}

    @property
    def effective_supported(self):
        return (
            self.verdict == "supported"
            and all(part.verdict == "supported" for part in self.parts)
            and all(
                relation.verdict in {"supported", "not_applicable"} for relation in self.relations
            )
        )


class AlignmentPayload(ContractModel):
    # Aggregate is a server projection, not a second independent model verdict.
    # Existing explicit aggregates remain accepted only when they agree below.
    outcome: Literal["supported", "unsupported"] | None = None
    units: tuple[_UnitDecision, ...] = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _legacy_aggregate(cls, value):
        if isinstance(value, dict):
            if "aggregate_outcome" in value:
                if "outcome" in value:
                    raise ValueError("only one explicit aggregate is allowed")
                value = {**value, "outcome": value["aggregate_outcome"]}
                del value["aggregate_outcome"]
            if "outcome" in value and value["outcome"] is None:
                raise ValueError("an explicit aggregate cannot be null")
        return value

    @model_validator(mode="after")
    def _derive_aggregate(self):
        derived = (
            "supported" if all(unit.effective_supported for unit in self.units) else "unsupported"
        )
        if (
            self.outcome is not None
            and self.outcome != derived
            and not (
                self.outcome == "supported"
                and all(unit.verdict == "supported" for unit in self.units)
                and derived == "unsupported"
            )
        ):
            raise ValueError("aggregate outcome contradicts individual unit verdicts")
        object.__setattr__(self, "outcome", derived)
        return self


class AlignmentProtocolError(ValueError):
    """A fixed server validation message safe to pass to protocol repair."""


def validate_alignment(
    payload: AlignmentPayload,
    units: list[dict],
    bank: dict[str, tuple[str, str]],
    statement_kind: str,
) -> str | None:
    """Validate receipt structure, then check a directly aligned frequency boundary."""
    expected = {unit["id"]: unit for unit in units}
    # Scope faults never enter protocol repair, even alongside malformed proofs.
    source_ids = {source_id for source_id, _ in bank.values()}
    source_alias_units = set()
    for decision in payload.units:
        for assessment in (decision, *decision.parts, *decision.relations):
            invalid = [quote_id for quote_id in assessment.evidence if quote_id not in bank]
            if any(value not in source_ids for value in invalid):
                logging.getLogger(__name__).warning(
                    "Alignment quote scope mismatch unit=%s invalid=%s allowed=%s",
                    decision.id[:64],
                    [value[:64] for value in invalid[:8]],
                    list(bank)[:32],
                )
                raise EvidencePromptScopeError("quote outside the supplied Evidence group")
            if invalid:
                source_alias_units.add(decision.id)
    if source_alias_units:
        # A selected E passage is in scope, but is not a Q proof; never translate it implicitly.
        raise AlignmentProtocolError(
            "units "
            + ", ".join(sorted(source_alias_units))
            + ": evidence contains selected E passage IDs instead of Q quote IDs. "
            "Choose the listed Q excerpts within the same candidate selection for every assessment; "
            "the E reference has not verified any assertion."
        )
    protocol_errors = []
    ids = [decision.id for decision in payload.units]
    if len(ids) != len(set(ids)) or set(ids) != set(expected):
        protocol_errors.append("unit decisions must cover each server-selected unit exactly once")
    failures = []
    absence_gaps = []
    failed_unit_ids = set()
    frequency_gap = None
    predecessors = {current["id"]: prior for prior, current in zip(units, units[1:])}
    successors = {prior["id"]: current for prior, current in zip(units, units[1:])}
    assessments = []
    for decision in payload.units:
        unit = expected.get(decision.id)
        if unit is None:
            continue
        recipient = unit.get("review_role") == "proposed_recipient_with_embedded_facts"
        if recipient or decision.verdict == "supported" or decision.parts or decision.relations:
            fragments = "".join(part.fragment for part in decision.parts)
            following = successors.get(decision.id)
            # Only an actual inter-clause separator may be absent from the receipt;
            # canonical text/offsets stay intact and every substantive part is still checked.
            boundary_only = (
                bool(fragments)
                and unit["text"].endswith(_CLAUSE_COMMA)
                and fragments == unit["text"][:-1]
                and following is not None
                and following["path"] == unit["path"]
                and following["start"] == unit["end"]
            )
            if not decision.parts or fragments != unit["text"] and not boundary_only:
                mismatch = next(
                    (
                        index
                        for index, (expected_char, actual_char) in enumerate(
                            zip(unit["text"], fragments)
                        )
                        if expected_char != actual_char
                    ),
                    min(len(unit["text"]), len(fragments)),
                )
                protocol_errors.append(
                    f"units[{decision.id}].parts must cover its exact text in order without gaps or overlap; "
                    f"first mismatch at character {mismatch}: expected {unit['text'][mismatch : mismatch + 24]!r}, "
                    f"received {fragments[mismatch : mismatch + 24]!r}. Copy the candidate text exactly, including conjunctions and punctuation."
                )
            if (
                len(decision.relations) != len(RELATION_ASPECTS)
                or {item.relation for item in decision.relations} != RELATION_ASPECTS
            ):
                protocol_errors.append(
                    f"units[{decision.id}].relations must assess every relation exactly once"
                )
        if recipient:
            # A proposed recipient is not an assertion that the source named
            # that role. Preserve fact checks within the same existing proof.
            if not decision.parts or any(part.part_role is None for part in decision.parts):
                protocol_errors.append(
                    f"units[{decision.id}] ({unit['path']}): recipient parts require part_role "
                    "proposed_recipient or asserted_fact; evaluate fit to proposed_action_unit_ids, "
                    "not whether the source names the proposed recipient"
                )
            if decision.parts and not any(
                part.part_role == "proposed_recipient" for part in decision.parts
            ):
                protocol_errors.append(
                    f"units[{decision.id}].parts: a typed audience needs a proposed_recipient part"
                )
            negative_facts = [
                part
                for part in decision.parts
                if part.part_role == "asserted_fact" and part.verdict != "supported"
            ]
            if decision.verdict == "supported" and decision.reason != "proposal":
                protocol_errors.append(
                    f"units[{decision.id}]: a supported typed audience uses proposal, with any asserted facts checked in parts"
                )
            if (
                decision.verdict != "supported"
                and decision.reason not in {"irrelevant_proposal", "uncertain"}
                and not negative_facts
            ):
                protocol_errors.append(
                    f"units[{decision.id}]: rejecting a recipient as a source fact requires "
                    "an actual negative asserted_fact part; absence of a proposed role from the source is not a factual gap"
                )
            for relation in decision.relations:
                if relation.relation == "action_object" and not (
                    (relation.verdict == "supported" and relation.reason == "proposal")
                    or (
                        relation.verdict == "unsupported"
                        and relation.reason == "irrelevant_proposal"
                    )
                    or (relation.verdict == "uncertain" and relation.reason == "uncertain")
                ):
                    protocol_errors.append(
                        f"units[{decision.id}].relations[action_object]: assess recipient fit "
                        "to proposed_action_unit_ids as proposal, irrelevant_proposal or uncertain; not source-name presence"
                    )
        elif any(part.part_role is not None for part in decision.parts):
            protocol_errors.append(
                f"units[{decision.id}].parts: recipient part_role is only valid for a typed recommendation audience"
            )
        assessments.append((decision, unit, None))
        assessments.extend(
            (part, {**unit, "text": part.fragment}, f"{decision.id}.parts[{index}]")
            for index, part in enumerate(decision.parts)
        )
        for relation in decision.relations:
            location = f"{decision.id}.relations[{relation.relation}]"
            if relation.verdict == "not_applicable":
                if (
                    relation.reason != "not_applicable"
                    or not relation.gap
                    or not relation.gap.strip()
                    or relation.evidence
                ):
                    protocol_errors.append(
                        f"{location}: not_applicable needs a reason and no source assertion"
                    )
                if relation.fact_fragment:
                    protocol_errors.append(
                        f"{location}: not_applicable cannot assert a fact fragment"
                    )
            else:
                assessments.append((relation, unit, location))
    for decision, unit, location in assessments:
        errors = []
        if (
            isinstance(decision, _PartDecision)
            and unit.get("review_role") == "proposed_recipient_with_embedded_facts"
        ):
            if decision.part_role == "proposed_recipient" and decision.reason not in {
                "proposal",
                "irrelevant_proposal",
                "uncertain",
            }:
                errors.append(
                    "a proposed_recipient part is checked for applicability, not as a source fact"
                )
            if decision.part_role == "asserted_fact" and (
                decision.reason in {"proposal", "presentation", "irrelevant_proposal"}
                or decision.verdict == "supported"
                and decision.reason != "source_support"
            ):
                errors.append(
                    "an asserted_fact part cannot bypass factual verification as a proposed recipient"
                )
        if len(set(decision.evidence)) != len(decision.evidence):
            errors.append("duplicate quote references")
        for quote_id in decision.evidence:
            if not bank[quote_id][1].strip():
                errors.append("quoted source must be nonempty text")
        if decision.fact_fragment is not None and (
            not decision.fact_fragment.strip() or decision.fact_fragment not in unit["text"]
        ):
            errors.append("fact_fragment must be an exact nonempty substring of its unit")
        if decision.verdict == "supported":
            if not decision.evidence and not (
                unit.get("neutral_label") and decision.reason == "presentation"
            ):
                errors.append(
                    "evidence: every positive unit requires a selected quote for support or relevant premise"
                )
            if decision.gap is not None:
                errors.append("positive unit cannot carry a rejection gap")
            if (
                location is None
                and statement_kind == "fact"
                and decision.reason in {"source_support", "presentation"}
            ):
                quotes = [bank[quote_id][1] for quote_id in decision.evidence]
                absence_gap = _unsupported_record_absence(unit, quotes)
                if absence_gap:
                    absence_gaps.append(absence_gap)
                    failed_unit_ids.add(unit["id"])
                elif (
                    decision.reason == "source_support"
                    and not unit["presentation_allowed"]
                    and len(quotes) == 1
                ):
                    local_frequency_gap = _lost_frequency(
                        unit, predecessors.get(unit["id"]), quotes[0]
                    )
                    if local_frequency_gap:
                        frequency_gap = frequency_gap or local_frequency_gap
                        failed_unit_ids.add(unit["id"])
            if decision.reason == "presentation":
                if not unit["presentation_allowed"]:
                    errors.append(
                        "body, item, audience and cell text cannot bypass review as presentation"
                    )
            elif decision.reason == "proposal":
                if statement_kind != "recommendation":
                    errors.append("only recommendations may be accepted as new proposals")
            elif decision.reason in {"source_support", "justified_inference"}:
                if decision.reason == "justified_inference" and statement_kind == "fact":
                    errors.append("a factual candidate cannot be reclassified as inference")
            else:
                errors.append("positive verdict conflicts with its reason")
        else:
            failed_unit_ids.add(unit["id"])
            # A unit need not repeat a matching child's specific rejection.
            # Every child still undergoes all structural, scope and gap checks.
            child_gap = (
                isinstance(decision, _UnitDecision)
                and decision.gap is None
                and any(
                    child.verdict == decision.verdict
                    and child.reason == decision.reason
                    and child.gap is not None
                    and child.gap.strip()
                    for child in (*decision.parts, *decision.relations)
                )
            )
            if (decision.gap is None or not decision.gap.strip()) and not child_gap:
                errors.append("a negative unit requires a specific gap or mismatch")
            if decision.verdict == "uncertain":
                if decision.reason != "uncertain":
                    errors.append("uncertain verdict requires uncertain reason")
            elif decision.reason not in {"contradiction", "insufficient", "irrelevant_proposal"}:
                errors.append("negative verdict conflicts with its reason")
            if decision.reason == "contradiction" and not decision.evidence:
                errors.append("contradiction requires a selected source quote")
            if decision.reason == "irrelevant_proposal" and statement_kind != "recommendation":
                errors.append("only recommendations can be irrelevant proposals")
            recipient_designation = unit.get(
                "review_role"
            ) == "proposed_recipient_with_embedded_facts" and (
                isinstance(decision, _PartDecision)
                and decision.part_role == "proposed_recipient"
                or isinstance(decision, _RelationDecision)
                and decision.relation == "action_object"
                or isinstance(decision, _UnitDecision)
                and decision.reason == "uncertain"
            )
            if (
                statement_kind == "recommendation"
                and decision.reason != "irrelevant_proposal"
                and not recipient_designation
                and not decision.fact_fragment
            ):
                errors.append("rejecting embedded facts in advice requires an exact fact_fragment")
            if decision.gap:
                # A row verdict must locate the cell/header, not leave private U IDs unexplained.
                located = (
                    f"{unit['path']} ({location or decision.id})"
                    if unit["path"].startswith("claim.content.rows[")
                    or unit["path"].startswith("claim.content.columns[")
                    else location
                )
                fragment = (
                    f"拒绝片段 {json.dumps(unit['text'], ensure_ascii=False)}；"
                    if unit["path"].startswith("claim.content.rows[")
                    else ""
                )
                failures.append(f"{located}: {fragment}{decision.gap}" if located else decision.gap)
        where = location or f"units[{decision.id}] ({unit['path']})"
        protocol_errors.extend(f"{where}: {error}" for error in errors)
    if protocol_errors:
        raise AlignmentProtocolError("\n".join(dict.fromkeys(protocol_errors)))
    if (payload.outcome == "supported") != (not failures):
        raise AlignmentProtocolError("aggregate outcome contradicts individual unit verdicts")
    # Each gap is already bounded by the completion budget. Preserve complete,
    # distinct feedback instead of cutting a condition or dropping later gaps.
    gaps = [*failures, *absence_gaps, frequency_gap]
    # Reuse validated unit decisions as repair context, never as a partial-row delivery.
    failed_paths = {expected[identifier]["path"] for identifier in failed_unit_ids}
    retained = [
        {key: unit[key] for key in ("path", "start", "end", "text")}
        for decision in payload.units
        if decision.effective_supported and decision.id not in failed_unit_ids
        for unit in (expected[decision.id],)
        if unit["path"] in failed_paths
    ]
    if retained:
        gaps.append(
            "同一字段已通过本次核验的片段，修订时保留其含义和限定，修订后仍须核验："
            + json.dumps(retained, ensure_ascii=False)
        )
    return "\n".join(dict.fromkeys(gap.strip() for gap in gaps if gap)) or None


def minimum_response(units: list[dict], statement_kind: str) -> str:
    """A lower-bound protocol size, not a promise that the actual output fits."""
    values = []
    for unit in units:
        reason = (
            "presentation"
            if unit["presentation_allowed"]
            else "proposal"
            if statement_kind == "recommendation"
            else "source_support"
        )
        assessment = {"evidence": ["Q1"], "reason": reason, "verdict": "supported"}
        values.append(
            {
                "id": unit["id"],
                **assessment,
                "parts": [
                    {
                        "fragment": unit["text"],
                        **assessment,
                        **(
                            {"part_role": "proposed_recipient"}
                            if unit.get("review_role") == "proposed_recipient_with_embedded_facts"
                            else {}
                        ),
                    }
                ],
                "relations": [
                    {"relation": relation, **assessment} for relation in sorted(RELATION_ASPECTS)
                ],
            }
        )
    return json.dumps({"units": values}, separators=(",", ":"))


AUDIENCE_INSTRUCTIONS = (
    "A typed audience has role proposed_recipient_with_embedded_facts and proposed_action_unit_ids linking "
    "its existing action units. It designates who is proposed to act, not who the source said existed or acted. "
    "Always provide complete parts and relations for this audience, including negative decisions. Each audience "
    "part has part_role proposed_recipient or asserted_fact: separate any claimed existing qualifications, "
    "events or relationships from the proposed recipient designation. Do not label an actual assertion a recipient "
    "to avoid checking it. Proposed recipients use proposal/irrelevant_proposal/uncertain; asserted facts use the "
    "ordinary factual reasons, never proposal or presentation. The action_object relation checks recipient fit "
    "to the linked action as proposal, irrelevant_proposal or uncertain, not whether the source names this role. "
    "A supported audience uses proposal; a factual rejection requires a negative asserted_fact part. "
    "All positive audience parts and applicable relations still need relevant Q; role designation alone does not "
    "prove relevance. Recipient labels have no keyword-based exemption. Other units must omit part_role. "
)

ALIGNMENT_INSTRUCTIONS = (
    "Server-bound row_provenance units are generated attribution metadata, not original source-table cells. "
    "Their position does not identify a same-numbered column in the input sheet. Check whether all substantive "
    "values in the associated output row meet the stated attribution, using those values' Q evidence; "
    "never require an original provenance field. A blank source column at that ordinal is irrelevant. "
    "For a typed table, a provenance cell such as 原文明确 asserts that the row's substantive "
    "values and field associations are supported; verify that assertion using the selected source rows. "
    "The source need not literally print the provenance annotation or its column heading. "
    "A generated source-type heading describes that supported attribution; it does not assert "
    "that an original table had a provenance column. Do not accept it when its "
    "values, units or subject attribution are unsupported. "
    "The server supplies review_units: fixed id, display path, exact start/end character offsets and text. "
    "These delimiter-based units are not guaranteed atomic assertions: check every clause and its full "
    "claim/row/column association. The server's review_role is derived only from candidate kind and typed "
    "column position. presentation_with_embedded_facts identifies output headings, not source-table headers: "
    "assess whether they accurately organize the associated values and check every embedded assertion, "
    "including units, dates, counts and qualifications. Lack of the same heading in the source is not a gap. "
    "For documents, governing_unit_ids identify the title and parent item that scope each child. "
    "Read these together, including the full content governed by a heading. A source recommendation elsewhere "
    "does not justify classifying a mandatory rule below that heading as advice. Preserve the source's "
    "obligation strength and attribution: requirements, prohibitions and prerequisites remain binding; "
    "optional source suggestions remain suggestions, and neither means an action already happened. "
    "Evaluate this association in polarity_condition; reject the misclassifying heading or affected unit "
    "with its exact location, source distinction and a specific gap, even when the isolated child sentence "
    "is quoted correctly. A neutral heading that accurately groups separately labelled rules and suggestions "
    "is valid. New recommendations may propose actions but cannot weaken or contradict an existing rule. "
    "This role grants no factual support and still requires evidence, parts and relations. "
    "source_fact cannot be accepted as a new proposal; supplementary_advice is an "
    "explicitly proposed column; preserved_content retains its existing fact/advice classification and "
    "is not automatically factual or pre-approved. Other recommendation and inference units still require "
    "embedded-fact review. Sentence order does not determine whether a clause proposes an action or "
    "asserts an existing fact. Recommendation action units retain proposal_with_embedded_facts throughout; "
    "assess each proposed action and each embedded factual assertion using their actual meaning. "
    "Evidence quotes are a lossless segmentation of each supplied E text; "
    "E IDs select source passages; evidence in every unit, part and relation must use listed Q IDs, never E IDs. "
    "Q IDs refer only to those exact excerpts. Reading a Q citation proves neither entailment nor truth. "
    "A paraphrase can use different words when the meaning is preserved. Compare frequency, degree, "
    "polarity, applicability, and time separately where they affect meaning. A topical match or a quote "
    "supporting a different relation, population, condition, or time is not support for this assertion. "
    "Listing several actions and several outcomes together does not establish a one-to-one mapping. "
    "If a candidate says respectively, pairs items, or assigns an outcome to one listed item, require "
    "evidence for each asserted pair, not merely co-occurrence of all terms. "
    "Check every member of a list, including examples and alternatives in parentheses. Support for one "
    "member does not transfer to another member or to a different time. "
    "An affirmative snapshot status does not establish whether a different field has no entries. "
    "For an asserted absence of records in a cell, heading, or prose, require an explicit negative entry or source statement "
    "about that field, subject, and time. A missing column or a historical snapshot alone supports "
    "only a scoped unknown about the missing information. "
    "The verdict assesses the answer's fidelity to evidence, not whether the underlying fact is known. "
    "A correctly bounded statement that the selected record cannot establish another field can be supported "
    "with source_support and the relevant record quotes; do not demand a negative source entry for that "
    "uncertainty statement. It must preserve the actual source scope and cannot assert document-wide absence. "
    "Use uncertain when the evidence leaves a material distinction unresolved and name that distinction. "
    "Use the server's verification_date to distinguish past dates from upcoming dates. It does not "
    "establish renewals, implementation, current service status, or information absent from the selected source. "
    'Return exactly {"units":[...]}: the server derives the overall outcome from all unit decisions. '
    f"Protocol {ALIGNMENT_PROTOCOL_VERSION}: every supported unit also requires parts and relations. "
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
    "only its existing concise rejection, without parts or relations, except the typed audience role above. A new proposal still checks every "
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
    "not a requirement that an output column label literally occur in the source table. "
    "Distinguish source-table headers needed to interpret source values from new output headers used "
    "to organize those verified values. Source-classification cells such as 原文明确 assert that the "
    "associated row is supported, not that the source contains the literal phrase 原文明确 or a source-type "
    "column. Verify that classification against the actual row evidence and cite those Q premises; "
    "a source label is never itself evidence for the row. If the row's facts or associations lack support, "
    "reject them even when labelled 原文明确. Do not reject a valid classification solely for absent label wording. "
    "For presentation and proposal, the quote establishes the relevant premise, "
    "not prior endorsement of the new label, proposed action or frequency. All embedded facts in proposals "
    "and preserved cells still need checking; no original source label is waived by a new advice column. "
    "Negative reasons: contradiction (requires Q and gap), insufficient (gap required; Q may be empty), "
    "irrelevant_proposal (recommendations only, specific gap required), or uncertain (uncertain verdict "
    "and gap required). A negative unit may omit a duplicate gap only when a fully valid negative part or relation "
    "supplies a nonempty gap with the same verdict and reason; individual negative parts/relations always require gaps. "
    "For advice rejected on embedded facts, contradiction/insufficient/uncertain "
    "also requires fact_fragment copied exactly from that unit identifying the existing fact asserted. "
    "A new proposed practice or frequency is not an existing fact, and its absence from source is not "
    "grounds for rejection. State the specific missing support or difference in gap; do not invent a quote "
    "to justify insufficient evidence. A positive unit has no gap. Do not omit "
    "units to fit output, change source scope, output Markdown or provide thought processes. "
)
