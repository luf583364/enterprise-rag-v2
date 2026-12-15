"""Map-only source groups retain atomic governed Evidence and verification."""

import json
from app.tests.test_attachment_semantic_entailment_verifier import checklist_response, _quote_text
import hashlib

import pytest
from pydantic import ValidationError

from app.application.analysis.attachment_semantic_analysis_strategy import (
    AttachmentSemanticAnalysisStrategy,
    _group_drafts,
    _group_map_items,
    _map_prompt,
    _map_citation_groups,
    _ProposalPayload,
    _restore_prompt_ids,
    _ProviderFailure,
    _Draft,
    _reduce_prompt,
)
from app.application.analysis.attachment_semantic_prompt_ids import EvidencePromptIds
from app.application.analysis.attachment_semantic_entailment_verifier import (
    AttachmentSemanticEntailmentVerifier,
)
from app.application.analysis.claim_verifier_v2 import ClaimVerifierV2
from app.domain.tokens.estimator import estimate_tokens
from app.tests._analysis_v2_fixtures import attachment_input


def source_input(count=6):
    source = attachment_input(text="Header: synthetic checks per period.")
    base = source.evidence.items[0]
    items = tuple(
        base.model_copy(
            update={
                "evidence_id": f"evidence-group-{index}",
                "candidate": base.candidate.model_copy(
                    update={
                        "content": base.candidate.content.model_copy(
                            update={
                                "chunk_id": f"{base.candidate.content.attachment_ref}:chunk:{index + 1}:{index:016x}",
                                "segment_id": f"row:{index + 1}",
                                "text": f"Synthetic row {index + 1}: complete.",
                                "token_estimate": 8,
                                "total_chunks": count,
                                "processed_chunks": count,
                                "sheet_name": "Plan",
                                "table_id": "table-plan",
                                "row_start": index + 1,
                                "row_end": index + 1,
                            }
                        )
                    }
                ),
            }
        )
        for index in range(count)
    )
    return source.model_copy(
        update={"evidence": source.evidence.model_copy(update={"items": items})}
    )


def prompt_data(prompt):
    return json.loads(prompt.split("EVIDENCE_DATA_START\n")[1].split("\nEVIDENCE_DATA_END")[0])


def _reuploaded_source(ref):
    source = source_input(3)
    items = tuple(
        item.model_copy(
            update={
                "evidence_id": hashlib.sha256(f"{ref}-{index}".encode()).hexdigest(),
                "candidate": item.candidate.model_copy(
                    update={
                        "subject_refs": (ref,),
                        "content": item.candidate.content.model_copy(
                            update={
                                "attachment_ref": ref,
                                "chunk_id": f"{ref}:chunk:{index + 1}:{index:016x}",
                                "manifest_hash": hashlib.sha256(ref.encode()).hexdigest(),
                            }
                        ),
                    }
                ),
            }
        )
        for index, item in enumerate(source.evidence.items)
    )
    return source.model_copy(
        update={
            "directive": source.directive.model_copy(update={"subject_refs": (ref,)}),
            "evidence": source.evidence.model_copy(
                update={"items": tuple(sorted(items, key=lambda i: i.evidence_id))}
            ),
        }
    )


def test_proposer_reupload_preserves_full_prompt_bytes_and_current_reference_binding():
    prompts, supports = [], []
    for ref in ("att_upload_a", "att_upload_b"):
        source = _reuploaded_source(ref)
        before = source.model_dump(mode="json")

        class Completion:
            def complete(self, request):
                assert request.operation == "proposal_map"
                prompts.append(request.prompt)
                return json.dumps(
                    {
                        "claims": [
                            {
                                "role": "finding",
                                "text": "Synthetic complete rows.",
                                "evidence_ids": [
                                    prompt_data(request.prompt)["evidence"][0]["evidence_id"]
                                ],
                            }
                        ]
                    }
                )

        result = AttachmentSemanticAnalysisStrategy(Completion()).propose(source)
        assert result.outcome == "ready"
        fact = next(
            item for item in result.claims if item.verification_mode == "semantic_entailment"
        )
        assert set(fact.evidence_ids) == {item.evidence_id for item in source.evidence.items}
        assert source.model_dump(mode="json") == before
        supports.append(set(fact.evidence_ids))
    assert prompts[0].encode("utf-8") == prompts[1].encode("utf-8")
    assert "att_upload_" not in prompts[0]
    assert not supports[0] & supports[1]


def test_proposer_same_name_files_keep_distinct_private_file_ids():
    first, second = _reuploaded_source("att_upload_a"), _reuploaded_source("att_upload_b")
    source = first.model_copy(
        update={
            "directive": first.directive.model_copy(
                update={"subject_refs": ("att_upload_a", "att_upload_b")}
            ),
            "evidence": first.evidence.model_copy(
                update={"items": (*second.evidence.items, *first.evidence.items)}
            ),
        }
    )
    captured = []

    class Completion:
        def complete(self, request):
            data = prompt_data(request.prompt)
            captured.append(data)
            return json.dumps(
                {
                    "claims": [
                        {
                            "role": "finding",
                            "text": "Synthetic first file.",
                            "evidence_ids": [data["evidence"][0]["evidence_id"]],
                        }
                    ]
                }
            )

    result = AttachmentSemanticAnalysisStrategy(Completion()).propose(source)
    assert result.outcome == "ready"
    assert captured[0]["files"] == [
        {"file_id": "F1", "file_name": first.evidence.items[0].candidate.content.file_name},
        {"file_id": "F2", "file_name": second.evidence.items[0].candidate.content.file_name},
    ]
    assert [
        {member["file_id"] for member in group["members"]} for group in captured[0]["evidence"]
    ] == [{"F1"}, {"F2"}]
    fact = next(item for item in result.claims if item.verification_mode == "semantic_entailment")
    assert set(fact.evidence_ids) == {item.evidence_id for item in first.evidence.items}
    assert not set(fact.evidence_ids) & {item.evidence_id for item in second.evidence.items}


def test_group_is_the_only_presented_reference_for_contiguous_source_context():
    items = source_input(3).evidence.items
    data = prompt_data(_map_prompt("Summarize", items))
    assert [unit["evidence_id"] for unit in data["evidence"]] == ["G1"]
    assert [part["text"] for part in data["evidence"][0]["members"]] == [
        item.candidate.content.text for item in items
    ]
    assert all("evidence_id" not in part for part in data["evidence"][0]["members"])


@pytest.mark.parametrize("hidden", ["E1", "evidence-group-0"])
def test_hidden_atomic_reference_cannot_bypass_presented_group(hidden):
    source = source_input(3)

    class Completion:
        def complete(self, request):
            return json.dumps(
                {"claims": [{"role": "finding", "text": "Complete.", "evidence_ids": [hidden]}]}
            )

    result = AttachmentSemanticAnalysisStrategy(Completion()).propose(source)
    assert result.outcome == "unsupported"
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_SCOPE_MISMATCH",)


def test_small_contiguous_rows_offer_explicit_source_group_without_text_loss():
    source = source_input(61)
    prompt = _map_prompt("Analyze", source.evidence.items)
    data = prompt_data(prompt)
    assert "A conclusion or overview must select the groups" in prompt
    assert "selecting all groups is not required" in prompt
    assert [unit["evidence_id"] for unit in data["evidence"]] == ["G1"]
    members = data["evidence"][0]["members"]
    assert [item["text"] for item in members] == [
        item.candidate.content.text for item in source.evidence.items
    ]
    assert members[0]["locator"]["sheet_name"] == "Plan"
    assert "table_id" not in members[0]["locator"]
    assert source.evidence.items[0].candidate.content.table_id == "table-plan"


@pytest.mark.parametrize("selection", ["group", "single"])
def test_only_explicitly_selected_group_expands_to_original_ids(selection):
    source = source_input() if selection == "group" else source_input(1)

    class Completion:
        def complete(self, request):
            data = prompt_data(request.prompt)
            ids = [data["evidence"][0]["evidence_id"]]
            return json.dumps(
                {
                    "claims": [
                        {
                            "role": "finding",
                            "text": "Synthetic rows are complete.",
                            "evidence_ids": ids,
                        }
                    ]
                }
            )

    result = AttachmentSemanticAnalysisStrategy(Completion()).propose(source)
    assert result.outcome == "ready"
    fact = next(c for c in result.claims if c.verification_mode == "semantic_entailment")
    expected = source.evidence.items if selection == "group" else source.evidence.items[:1]
    assert fact.evidence_ids == tuple(item.evidence_id for item in expected)
    assert all(not eid.startswith("G") for claim in result.claims for eid in claim.evidence_ids)


@pytest.mark.parametrize(
    "field,value",
    [
        ("attachment_ref", "other-attachment"),
        ("source_content_hash", "f" * 64),
        ("manifest_hash", "f" * 64),
        ("chunk_manifest_hash", "f" * 64),
        ("sheet_name", "Other"),
        ("table_id", "other-table"),
        ("chunker_version", "unknown"),
        ("chunk_id", "unrecoverable-order"),
    ],
)
def test_groups_do_not_cross_source_or_structure_boundaries(field, value):
    items = list(source_input(2).evidence.items)
    item = items[1]
    items[1] = item.model_copy(
        update={
            "candidate": item.candidate.model_copy(
                update={
                    "content": item.candidate.content.model_copy(update={field: value}),
                }
            )
        }
    )
    assert all(
        "members" not in unit
        for unit in prompt_data(_map_prompt("Analyze", tuple(items)))["evidence"]
    )


def test_ordinal_gap_preserves_source_boundary():
    source = source_input(3)
    first, _, third = source.evidence.items
    assert all(
        "members" not in unit
        for unit in prompt_data(_map_prompt("Analyze", (first, third)))["evidence"]
    )


def test_one_map_preserves_complete_context_beyond_original_chunk_token_target():
    source = source_input(61)
    items = tuple(
        item.model_copy(
            update={
                "candidate": item.candidate.model_copy(
                    update={
                        "content": item.candidate.content.model_copy(
                            update={
                                "text": f"Row {index}: " + "synthetic context " * 13,
                                "chunk_target_tokens": 2000,
                            }
                        ),
                    }
                )
            }
        )
        for index, item in enumerate(source.evidence.items)
    )
    assert sum(estimate_tokens(item.candidate.content.text) for item in items) > 2000
    ids = EvidencePromptIds(item.evidence_id for item in items)
    groups = _map_citation_groups(items, ids)
    assert groups == {"G1": tuple(item.evidence_id for item in items)}
    query = "Analyze"
    prompt = _map_prompt(query, items, document_template=True, prompt_ids=ids)
    budget = estimate_tokens(prompt)
    assert _group_map_items(
        query,
        items,
        token_budget=budget,
        prompt_ids=ids,
        document_template=True,
    ) == [items]
    batches = _group_map_items(
        query,
        items,
        token_budget=8000,
        prompt_ids=ids,
        document_template=True,
    )
    assert len(batches) > 1
    assert tuple(item for batch in batches for item in batch) == items
    for batch in batches:
        assert (
            estimate_tokens(
                _map_prompt(
                    query,
                    batch,
                    document_template=True,
                    prompt_ids=ids,
                )
            )
            <= 8000
        )


def test_context_groups_still_stop_at_256_original_members():
    items = source_input(257).evidence.items
    ids = EvidencePromptIds(item.evidence_id for item in items)
    groups = _map_citation_groups(items, ids)
    assert groups == {"G1": tuple(item.evidence_id for item in items[:256])}
    data = prompt_data(_map_prompt("Analyze", items, prompt_ids=ids, citation_groups=groups))
    assert [unit["evidence_id"] for unit in data["evidence"]] == ["G1", "E257"]


def proposal(*references):
    return _ProposalPayload.model_validate(
        {
            "claims": [
                {
                    "role": "finding",
                    "text": "Synthetic rows are complete.",
                    "evidence_ids": references,
                }
            ]
        }
    )


def test_reduce_groups_use_the_actual_document_template_budget():
    items = source_input(2).evidence.items
    ids = EvidencePromptIds(item.evidence_id for item in items)
    drafts = tuple(_Draft(proposal(item.evidence_id).claims, (item.evidence_id,)) for item in items)
    query = "Summarize"
    budget = estimate_tokens(_reduce_prompt(query, drafts, document_template=True, prompt_ids=ids))
    assert _group_drafts(
        query,
        list(drafts),
        token_budget=budget,
        prompt_ids=ids,
        document_template=True,
    ) == [drafts]


@pytest.mark.parametrize(
    "references,reason",
    [
        (("G1", "E1"), "ATTACHMENT_SEMANTIC_PROPOSAL_SCOPE_MISMATCH"),
        (("G999",), "ATTACHMENT_SEMANTIC_PROPOSAL_SCOPE_MISMATCH"),
        (("G1", "evidence-group-0"), "ATTACHMENT_SEMANTIC_PROPOSAL_SCOPE_MISMATCH"),
    ],
)
def test_unknown_or_overlapping_references_are_rejected(references, reason):
    items = source_input().evidence.items
    allowed = {item.evidence_id for item in items}
    ids = EvidencePromptIds(item.evidence_id for item in items)
    with pytest.raises(_ProviderFailure) as exc:
        _restore_prompt_ids(
            proposal(*references), ids, allowed, citation_groups=_map_citation_groups(items, ids)
        )
    assert exc.value.reason_code == reason


def test_cross_map_group_and_reduce_group_are_rejected():
    items = source_input(4).evidence.items
    ids = EvidencePromptIds(item.evidence_id for item in items)
    groups = _map_citation_groups(items, ids)
    with pytest.raises(_ProviderFailure, match="SCOPE_MISMATCH"):
        _restore_prompt_ids(proposal("G1"), ids, {items[0].evidence_id}, citation_groups=groups)
    with pytest.raises(_ProviderFailure, match="SCOPE_MISMATCH"):
        _restore_prompt_ids(proposal("G1"), ids, {item.evidence_id for item in items})
    later = _map_citation_groups(items[2:], ids)
    assert set(later) == {"G3"}
    with pytest.raises(_ProviderFailure, match="SCOPE_MISMATCH"):
        _restore_prompt_ids(
            proposal("G1"), ids, {item.evidence_id for item in items[2:]}, citation_groups=later
        )


def test_strategy_second_map_cannot_reuse_first_map_group():
    source = source_input(4)
    items = tuple(
        item.model_copy(
            update={
                "candidate": item.candidate.model_copy(
                    update={
                        "content": item.candidate.content.model_copy(
                            update={"text": "Synthetic complete row. " * 80}
                        ),
                    }
                )
            }
        )
        for item in source.evidence.items
    )
    source = source.model_copy(
        update={"evidence": source.evidence.model_copy(update={"items": items})}
    )
    ids = EvidencePromptIds(item.evidence_id for item in items)
    limit = (
        estimate_tokens(_map_prompt(source.directive.resolved_query, items[:2], prompt_ids=ids)) + 1
    )

    class Completion:
        operations = []
        first_group = None

        def complete(self, request):
            self.operations.append(request.operation)
            assert request.operation == "proposal_map"
            data = prompt_data(request.prompt)
            current = data["evidence"][0]["evidence_id"]
            if self.first_group is None:
                self.first_group = current
            else:
                assert current != self.first_group
            return json.dumps(
                {
                    "claims": [
                        {
                            "role": "finding",
                            "text": "Synthetic complete rows.",
                            "evidence_ids": [self.first_group],
                        }
                    ]
                }
            )

    completion = Completion()
    result = AttachmentSemanticAnalysisStrategy(completion, max_input_tokens=limit).propose(source)
    assert result.outcome == "unsupported"
    assert result.reason_codes == ("ATTACHMENT_SEMANTIC_PROPOSAL_SCOPE_MISMATCH",)
    assert completion.operations == ["proposal_map", "proposal_map"]


def test_overlapping_groups_are_rejected_without_set_deduplication():
    items = source_input(3).evidence.items
    ids = EvidencePromptIds(item.evidence_id for item in items)
    allowed = {item.evidence_id for item in items}
    groups = {
        "G1": tuple(item.evidence_id for item in items[:2]),
        "G2": tuple(item.evidence_id for item in items[1:]),
    }
    with pytest.raises(_ProviderFailure, match="RESPONSE_INVALID"):
        _restore_prompt_ids(proposal("G1", "G2"), ids, allowed, citation_groups=groups)


def test_repeated_group_reference_is_invalid_before_expansion():
    with pytest.raises(ValidationError, match="unique"):
        proposal("G1", "G1")


def test_canonical_group_name_collision_cannot_expose_a_hidden_member():
    items = list(source_input(2).evidence.items)
    items[0] = items[0].model_copy(update={"evidence_id": "G1"})
    ids = EvidencePromptIds(item.evidence_id for item in items)
    allowed = {item.evidence_id for item in items}
    groups = _map_citation_groups(tuple(items), ids)
    assert "G1" not in groups and len(groups) == 1
    with pytest.raises(_ProviderFailure, match="SCOPE_MISMATCH"):
        _restore_prompt_ids(proposal("G1"), ids, allowed, citation_groups=groups)
    selected = _restore_prompt_ids(
        proposal(next(iter(groups))), ids, allowed, citation_groups=groups
    )
    assert selected.claims[0].evidence_ids == tuple(item.evidence_id for item in items)


def test_expansion_still_validates_formal_reference_bound():
    items = source_input(257).evidence.items
    ids = EvidencePromptIds(item.evidence_id for item in items)
    allowed = {item.evidence_id for item in items}
    with pytest.raises(_ProviderFailure, match="RESPONSE_INVALID"):
        _restore_prompt_ids(
            proposal("G1"),
            ids,
            allowed,
            citation_groups={"G1": tuple(item.evidence_id for item in items)},
        )


def test_reduction_and_verification_receive_only_atomic_original_evidence():
    source = source_input(4)
    items = source.evidence.items
    ids = EvidencePromptIds(item.evidence_id for item in items)
    canonical = _restore_prompt_ids(
        proposal("G1"),
        ids,
        {item.evidence_id for item in items},
        citation_groups=_map_citation_groups(items, ids),
    )
    reduced_prompt = _reduce_prompt(
        "Analyze",
        (_Draft(canonical.claims, tuple(item.evidence_id for item in items)),),
        prompt_ids=ids,
    )
    reduced = json.loads(reduced_prompt.split("DRAFT_DATA_START\n")[1].split("\nDRAFT_DATA_END")[0])
    assert reduced["unverified_drafts"][0]["claims"][0]["evidence_ids"] == ["E1", "E2", "E3", "E4"]
    assert "citation_groups" not in reduced_prompt

    class Completion:
        def complete(self, request):
            return json.dumps(
                {
                    "claims": [
                        {
                            "role": "finding",
                            "text": "Synthetic rows are complete.",
                            "evidence_ids": ["G1"],
                        }
                    ]
                }
            )

    result = AttachmentSemanticAnalysisStrategy(Completion()).propose(source)
    fact = next(c for c in result.claims if c.verification_mode == "semantic_entailment")

    class Verify:
        def complete(self, request):
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            assert [_quote_text(e) for e in data["evidence"]] == [
                item.candidate.content.text for item in items
            ]
            assert "G1" not in data["claim"]["evidence_ids"]
            return checklist_response(
                json.dumps({"outcome": "supported", "evidence_scope": "supplied_group"}), request
            )

    verified = AttachmentSemanticEntailmentVerifier(Verify()).verify(fact, source.evidence)
    assert verified.evidence_ids == tuple(sorted(item.evidence_id for item in items))


def test_complete_group_prompt_still_enforces_existing_input_budget():
    source = source_input(61)
    # The tiny fixture defaults to 32 claims; real full-text runtime admits the
    # existing coverage facts separately. This fixture budget covers 61 facts.
    source = source.model_copy(
        update={"budget": source.budget.model_copy(update={"max_claims": 128})}
    )

    class Completion:
        calls = 0

        def complete(self, request):
            self.calls += 1
            assert estimate_tokens(request.prompt) <= 8000
            data = prompt_data(request.prompt)
            return json.dumps(
                {
                    "claims": [
                        {
                            "role": "finding",
                            "text": "Synthetic rows are complete.",
                            "evidence_ids": [data["evidence"][0]["evidence_id"]],
                        }
                    ]
                }
            )

    completion = Completion()
    result = AttachmentSemanticAnalysisStrategy(completion).propose(source)
    assert result.outcome == "ready" and completion.calls == 1


@pytest.mark.parametrize("valid_action", [True, False])
def test_explicit_group_keeps_audience_context_for_independent_action_verification(valid_action):
    source = source_input(2)
    texts = ("The review owner is Team Alpha.", "The quarterly plan requires two checks.")
    items = tuple(
        item.model_copy(
            update={
                "candidate": item.candidate.model_copy(
                    update={
                        "content": item.candidate.content.model_copy(update={"text": text}),
                    }
                )
            }
        )
        for item, text in zip(source.evidence.items, texts, strict=True)
    )
    source = source.model_copy(
        update={"evidence": source.evidence.model_copy(update={"items": items})}
    )
    action_text = (
        "Team Alpha should review the check records."
        if valid_action
        else "Team Beta must impose a penalty."
    )

    class Propose:
        def complete(self, request):
            data = prompt_data(request.prompt)
            assert [unit["evidence_id"] for unit in data["evidence"]] == ["G1"]
            return json.dumps(
                {
                    "claims": [
                        {"role": "finding", "text": texts[1], "evidence_ids": ["G1"]},
                        {"role": "action", "text": action_text, "evidence_ids": ["G1"]},
                    ]
                }
            )

    class Verify:
        calls = []

        def complete(self, request):
            data = json.loads(
                request.prompt.split("VERIFICATION_DATA_START\n")[1].split(
                    "\nVERIFICATION_DATA_END"
                )[0]
            )
            self.calls.append(data)
            assert [_quote_text(item) for item in data["evidence"]] == list(texts)
            if data["claim"]["statement_kind"] == "fact":
                # Private alignment may cite the relevant row; formal support still binds the selected group.
                return checklist_response(
                    json.dumps({"outcome": "supported", "evidence_ids": ["E2"]}), request
                )
            assert data["claim"]["text"] == action_text
            return checklist_response(
                json.dumps(
                    {
                        "outcome": "supported" if valid_action else "unsupported",
                        "evidence_scope": "supplied_group",
                    }
                ),
                request,
            )

    candidates = AttachmentSemanticAnalysisStrategy(Propose()).propose(source)
    action = next(claim for claim in candidates.claims if claim.statement_kind == "recommendation")
    completion = Verify()
    result = ClaimVerifierV2(
        semantic_verifier=AttachmentSemanticEntailmentVerifier(completion)
    ).verify(source, candidates)
    assert len(completion.calls) == 2
    assert (action.claim_id in {claim.claim_id for claim in result.verified_claims}) is valid_action
    if not valid_action:
        assert any(
            claim.claim_id == action.claim_id
            and claim.reason_code == "ATTACHMENT_SEMANTIC_NOT_ENTAILED"
            for claim in result.rejected_claims
        )


@pytest.mark.parametrize("selection", ["E1", "evidence-group-0"])
def test_presented_singleton_keeps_alias_and_canonical_compatibility(selection):
    items = source_input(1).evidence.items
    ids = EvidencePromptIds(item.evidence_id for item in items)
    restored = _restore_prompt_ids(
        proposal(selection), ids, {items[0].evidence_id}, citation_groups={}
    )
    assert restored.claims[0].evidence_ids == (items[0].evidence_id,)
