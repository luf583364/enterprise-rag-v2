from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from app.application.orchestration.artifact_resolver import ResolvedKnowledgeBaseRetrievalArtifacts
from app.application.access.knowledge_base_access_guard import KnowledgeBaseSourceBinding
from app.application.knowledge_base.retrieval_service import RetrievalService
from app.domain.ingestion.parsers.base import MergedRange, ParsedTable
from app.domain.knowledge_base.documents import ContentVersionManifestItem
from app.domain.knowledge_base.errors import KnowledgeBaseSnapshotError
from app.domain.retrieval.planner import RetrievalIndexBinding, RetrievalPlanner
from app.domain.retrieval.table_text_renderer import render_table_text_records
from app.domain.table_facts.preprocess import preprocess_table
from app.domain.table_facts.repository import InMemoryTableFactRepository
from app.domain.tokens.estimator import estimate_tokens
from app.infrastructure.vector.base import ScoredRecord, VectorRecord
from app.infrastructure.vector.memory_store import InMemoryVectorStore
from app.infrastructure.vector.sqlite_store import SqliteVectorStore
from app.infrastructure.persistence.db import init_db, make_engine, make_session_factory
from app.tests.test_knowledge_base_snapshot_pinning import _snapshot_ref
from app.tests.test_knowledge_base_realtime_security import _grant


def test_repeated_ocr_caption_does_not_replace_real_headers_or_use_body_as_title():
    raw = [
        ["差旅标准"] * 5,
        ["项目", "地区", "类别", "经理级及以上", "其他级别"],
        ["住宿费（元）", "甲市", "全市", "600", "400"],
        ["乙地区", "", "", "", ""],
    ]
    parsed = preprocess_table(ParsedTable(table_id="t", page=1, raw_matrix=raw))

    assert parsed.raw_matrix == raw
    assert parsed.title_candidates == ["差旅标准"]
    assert parsed.header_row_indices == [1]
    assert parsed.data_row_start == 2
    assert parsed.headers == ["项目", "地区", "类别", "经理级及以上", "其他级别"]
    assert [row.row_id for row in parsed.rows] == ["r2", "r3"]
    assert parsed.rows[0].cells["其他级别"] == "400"
    records = render_table_text_records(parsed, kb_id="kb", file_id="doc", file_name="policy.png")
    assert "经理级及以上=600; 其他级别=400" in records[0].text
    assert records[0].metadata["source_span"] == "p1:r2"


def test_explicit_multilevel_merged_header_preserves_leaf_and_group_labels():
    table = ParsedTable(
        table_id="t",
        raw_matrix=[
            ["型号", "性能", ""],
            ["", "强度", "模量"],
            ["GQ35", "3500", "230"],
        ],
        merged_ranges=[
            MergedRange(row_start=0, row_end=1, col_start=0, col_end=0),
            MergedRange(row_start=0, row_end=0, col_start=1, col_end=2),
        ],
    )
    result = preprocess_table(table)

    assert result.headers == ["型号", "性能 / 强度", "性能 / 模量"]
    assert result.header_row_indices == [0, 1]
    assert result.data_row_start == 2
    assert len(result.rows) == 1
    assert result.rows[0].cells == {"型号": "GQ35", "性能 / 强度": "3500", "性能 / 模量": "230"}


def test_table_text_retains_unnamed_columns_without_inventing_fact_fields():
    table = preprocess_table(
        ParsedTable(
            table_id="limits",
            page=3,
            raw_matrix=[
                ["", "限值（mm）", "许可"],
                ["有行名但无值", "", ""],
                ["", "", ""],
                ["校准件", "0", "否"],
            ],
        )
    )
    assert [row.row_id for row in table.rows] == ["r1", "r3"]
    assert table.headers[0] == ""
    assert table.rows[1].cells == {"限值(mm)": "0", "许可": "否"}

    records = render_table_text_records(table, kb_id="kb", file_id="doc", file_name="limits.pdf")
    assert [record.metadata["source_span"] for record in records] == ["p3:r1", "p3:r3"]
    assert "第1列=有行名但无值" in records[0].text
    assert "第1列=校准件; 限值(mm)=0; 许可=否" in records[1].text


def test_duplicate_table_headers_never_overwrite_a_literal_column_name():
    table = preprocess_table(
        ParsedTable(
            table_id="sizes",
            raw_matrix=[["项目", "尺寸", "尺寸", "尺寸#1"], ["试样", "10", "20", "30"]],
        )
    )
    assert len(set(table.headers)) == 4
    assert list(table.rows[0].cells.values()) == ["试样", "10", "20", "30"]
    assert table.rows[0].cells["尺寸#1"] == "30"


def test_empty_merged_corner_does_not_turn_first_data_row_into_headers():
    table = preprocess_table(
        ParsedTable(
            table_id="sizes",
            raw_matrix=[["", "型号A", "型号B"], ["", "12K", "24K"], ["行业", "", ""]],
            merged_ranges=[MergedRange(row_start=0, row_end=1, col_start=0, col_end=0)],
        )
    )
    assert table.header_row_indices == [0]
    assert table.rows[0].cells == {"型号A": "12K", "型号B": "24K"}


def test_vertical_body_merge_does_not_extend_headers_into_data():
    table = ParsedTable(
        table_id="t",
        raw_matrix=[["型号", "值"], ["A", "1"], ["", "2"]],
        merged_ranges=[MergedRange(row_start=1, row_end=2, col_start=0, col_end=0)],
    )
    result = preprocess_table(table)
    assert result.header_row_indices == [0]
    assert [row.cells["型号"] for row in result.rows] == ["A", "A"]


REF = _snapshot_ref("kb-a", 1)
COLLECTION = "immutable-policy"


def _record(row: int, *, table: str = "t", text: str | None = None) -> VectorRecord:
    return VectorRecord(
        id=f"doc:{table}:table_text:r{row}",
        text=text
        or (
            "table_title: bad sparse title\nheaders: caption / caption#1 / caption#2\n"
            + {
                1: "row: caption=城市; caption#1=经理级; caption#2=其他级别",
                2: "row: caption=甲市; caption#1=600; caption#2=400",
            }.get(row, f"row: caption=乙市; caption#1={row}; caption#2=350")
        ),
        metadata={
            "kb_id": REF.kb_id,
            "file_id": "doc",
            "document_id": "doc",
            "revision_id": "rev-1",
            "revision_content_hash": "a" * 64,
            "content_version_id": REF.content_version_id,
            "enabled": True,
            "chunk_type": "table_text",
            "table_id": table,
            "row_id": f"r{row}",
            "source_span": f"p1:r{row}",
            "page": 1,
        },
    )


class _Vector(InMemoryVectorStore):
    def __init__(self, records, selected):
        super().__init__()
        self.upsert(COLLECTION, records)
        self.selected = selected
        self.reads = []
        self.extra = []
        self.failure = None

    def query(self, collection, text, *, top_k=5, where=None):
        assert collection == COLLECTION
        assert where["kb_id"] == REF.kb_id
        return [ScoredRecord(record=item, score=0.8) for item in self.selected[:top_k]]

    def list_by_file(self, collection, file_id, *, kb_id=None, limit=None):
        self.reads.append((collection, file_id, kb_id, limit))
        if self.failure:
            raise self.failure
        return super().list_by_file(collection, file_id, kb_id=kb_id, limit=limit) + self.extra


def _service(*, max_items=4, max_tokens=6000, selected_rows=(46,), record_count=48):
    records = [_record(row) for row in range(1, record_count + 1)]
    # This second table must never be attached to the selected table's evidence.
    records.append(_record(1, table="unrelated", text="unrelated secret-looking context"))
    vector = _Vector(records, [records[row - 1] for row in selected_rows])
    artifacts = ResolvedKnowledgeBaseRetrievalArtifacts(
        snapshot_ref=REF,
        document_index_binding=RetrievalIndexBinding(COLLECTION, REF.document_index_version_id),
        document_chunk_ids=tuple(sorted(item.id for item in records)),
        table_fact_index_version_id=REF.table_fact_index_version_id,
        table_facts=(),
        content_version_manifest=(
            ContentVersionManifestItem(
                document_id="doc",
                revision_id="rev-1",
                revision_number=1,
                content_hash="a" * 64,
                display_name="policy.png",
                enabled=True,
            ),
        ),
    )
    resolver = SimpleNamespace(resolve_knowledge_base_snapshot=lambda ref: artifacts)
    planner = RetrievalPlanner(
        InMemoryTableFactRepository(), vector, collection=COLLECTION, require_pinned_artifacts=True
    )
    service = RetrievalService(
        planner,
        query_policy={
            "single_fact": {
                "candidate_k": 15,
                "rerank_top_n": 8,
                "context_top_n": max_items,
                "max_context_tokens": max_tokens,
            }
        },
        knowledge_base_artifact_resolver=resolver,
    )
    return service, vector, resolver, artifacts


def _retrieve(service, **kwargs):
    return service.retrieve(
        "正常员工出差住酒店的标准是多少？", REF.kb_id, snapshot_ref=REF, **kwargs
    )


def test_pinned_row_receives_original_starting_rows_with_exact_lineage_and_no_rewrite():
    service, vector, _, _ = _service()
    before = vector.selected[0].model_copy(deep=True)
    pack = _retrieve(service)

    assert [item.row_id for item in pack.items] == ["r1", "r2", "r46"]
    assert all(item.table_id == "t" and item.file_id == "doc" for item in pack.items)
    assert [item.knowledge_base_lineage.chunk_id for item in pack.items] == [
        "doc:t:table_text:r1",
        "doc:t:table_text:r2",
        "doc:t:table_text:r46",
    ]
    assert all(item.knowledge_base_lineage.kb_release_id == REF.release_id for item in pack.items)
    assert all(item.index_version == REF.document_index_version_id for item in pack.items)
    assert pack.items[-1].text == before.text
    assert vector.selected[0] == before
    assert vector.reads == [(COLLECTION, "doc", REF.kb_id, 513)]
    assert pack.context_selected_count == 3
    assert pack.context_tokens == sum(estimate_tokens(item.text) for item in pack.items)


@pytest.mark.parametrize(
    "same_table,filled,filtered,expected",
    [
        (True, True, False, ["r46", "r47"]),
        (True, False, False, ["r46"]),
        (False, True, False, ["r46"]),
        (True, True, True, ["r46"]),
    ],
)
def test_spreadsheet_section_uses_only_the_adjacent_pinned_data_row(
    same_table, filled, filtered, expected
):
    service, vector, _, _ = _service(record_count=570)
    prefix = "table_title: Materials\nheaders: Type / Strength / Modulus\nrow: "
    heading = _record(46, text=prefix + "Type=Carbon fibers; Strength=; Modulus=")
    data = _record(
        47,
        table="t" if same_table else "other",
        text=(prefix + "Type=12K; Strength=5490; Modulus=" + ("290" if filled else "")),
    )
    for record in (heading, data):
        record.metadata.update(
            source_type="xlsx", sheet_name="Sheet", source_span=f"Sheet:{record.metadata['row_id']}"
        )
    if not same_table:
        data.id = "doc:t:table_text:r47"
    vector.upsert(COLLECTION, [heading, data])
    vector.selected = [heading]
    pack = service.retrieve(
        "Carbon fibers strength and modulus",
        REF.kb_id,
        snapshot_ref=REF,
        required_subjects=("Carbon fibers",),
        metadata_filter={"source_span_in": ("Sheet:r46",)} if filtered else None,
    )
    assert [item.row_id for item in pack.items] == expected
    assert vector.reads == []
    if len(expected) == 2:
        assert pack.items[1].text == data.text
        assert pack.items[1].source_span == "Sheet:r47"
        assert pack.items[1].knowledge_base_lineage.chunk_id == data.id


def test_same_table_context_deduplicates_already_selected_first_rows():
    service, vector, _, _ = _service(selected_rows=(1, 46))
    pack = _retrieve(service)
    assert [item.row_id for item in pack.items] == ["r1", "r2", "r46"]
    assert len(vector.reads) == 1


@pytest.mark.parametrize("limits", [{"max_items": 2}, {"record_count": 513}])
def test_context_overflow_is_explicit_and_never_delivers_unbound_numbers(limits):
    service, _, _, _ = _service(**limits)
    with pytest.raises(KnowledgeBaseSnapshotError, match="TABLE_CONTEXT_BUDGET_EXCEEDED"):
        _retrieve(service)


def test_full_added_header_text_counts_toward_existing_token_budget():
    service, vector, _, _ = _service(max_tokens=500)
    assert estimate_tokens(vector.selected[0].text) < 500
    original_header = vector.list_by_file(COLLECTION, "doc", kb_id=REF.kb_id)[0]
    original_header.text += "\n" + "原始表头备注" * 1000
    assert estimate_tokens(original_header.text) > 500
    with pytest.raises(KnowledgeBaseSnapshotError, match="TABLE_CONTEXT_BUDGET_EXCEEDED"):
        _retrieve(service)
    assert original_header.text.endswith("原始表头备注" * 1000)


@pytest.mark.parametrize("mutation", ["cross_kb", "cross_file", "outside_index", "revision"])
def test_context_cannot_escape_pinned_membership_or_lineage(mutation):
    service, vector, resolver, artifacts = _service()
    if mutation == "outside_index":
        resolver.resolve_knowledge_base_snapshot = lambda ref: replace(
            artifacts,
            document_chunk_ids=tuple(
                chunk for chunk in artifacts.document_chunk_ids if not chunk.endswith(":r1")
            ),
        )
    elif mutation == "revision":
        records = vector.list_by_file(COLLECTION, "doc", kb_id=REF.kb_id)
        records[0].metadata["revision_id"] = "unpublished-revision"
    else:
        bad = _record(0)
        bad.metadata["kb_id" if mutation == "cross_kb" else "file_id"] = "forbidden"
        vector.extra = [bad]
    with pytest.raises(
        (KnowledgeBaseSnapshotError, ValueError), match="[Bb][Ii][Nn][Dd][Ii][Nn][Gg]|lineage"
    ):
        _retrieve(service)


def test_current_authorization_is_rechecked_before_context_read():
    service, vector, _, _ = _service()
    stages = []
    grant = _grant(knowledge_base_ids=(REF.kb_id,), document_ids=("doc",))
    bindings = (
        KnowledgeBaseSourceBinding(
            source_id=grant.authorized_source_ids[0],
            kb_id=REF.kb_id,
            document_ids=grant.document_ids,
        ),
    )

    def guard(**kwargs):
        assert kwargs["scope_grant"] is grant
        assert kwargs["source_bindings"] == bindings
        assert kwargs["snapshot_refs"] == (REF,)
        stages.append(kwargs["stage"])
        if len(stages) == 2:
            raise KnowledgeBaseSnapshotError("KNOWLEDGE_BASE_REALTIME_ACCESS_DENIED")

    service.revalidate_snapshot_access = guard
    with pytest.raises(KnowledgeBaseSnapshotError, match="REALTIME_ACCESS_DENIED"):
        _retrieve(
            service,
            scope_grant=grant,
            source_bindings=bindings,
            auth_session_id="session",
            identity_version="v1",
        )
    assert stages == ["backend_read", "backend_read"]
    assert vector.reads == []


def test_well_formed_headers_do_not_add_an_unnecessary_read():
    service, vector, _, _ = _service()
    vector.selected[
        0
    ].text = "headers: 城市 / 经理级 / 其他级\nrow: 城市=甲; 经理级=600; 其他级=400"
    assert len(_retrieve(service).items) == 1
    assert vector.reads == []


def test_context_read_failure_never_retries_or_changes_source():
    service, vector, _, _ = _service()
    vector.failure = RuntimeError("backend failed")
    with pytest.raises(RuntimeError, match="backend failed"):
        _retrieve(service)
    assert vector.reads == [(COLLECTION, "doc", REF.kb_id, 513)]


def test_metadata_scope_must_include_original_header_not_just_later_rows():
    service, vector, _, _ = _service()
    records = vector.list_by_file(COLLECTION, "doc", kb_id=REF.kb_id)
    for record in records:
        record.metadata["confidentiality_level"] = "internal"
    records[0].metadata["confidentiality_level"] = "restricted"
    with pytest.raises(KnowledgeBaseSnapshotError, match="TABLE_CONTEXT_UNAVAILABLE"):
        _retrieve(service, metadata_filter={"confidentiality_level": "internal"})


def test_context_group_displaces_lower_ranked_prose_within_original_count_budget():
    service, vector, _, _ = _service()
    original_row = vector.selected[0]
    prose = []
    for index in range(3):
        record = _record(100 + index, text=f"ordinary prose {index}")
        record.metadata.update(table_id=None, row_id=None, chunk_type="text")
        prose.append(record)
    vector.upsert(COLLECTION, prose)
    vector.selected = [*prose[:2], original_row, prose[-1]]
    artifacts = service._knowledge_base_artifact_resolver.resolve_knowledge_base_snapshot(REF)
    service._knowledge_base_artifact_resolver.resolve_knowledge_base_snapshot = lambda ref: replace(
        artifacts,
        document_chunk_ids=tuple(sorted([*artifacts.document_chunk_ids, *(r.id for r in prose)])),
    )
    pack = _retrieve(service)
    assert [item.row_id for item in pack.items] == ["r1", "r2", "r46", None]
    assert pack.context_selected_count == 4
    assert pack.context_dropped_count == 2
    assert pack.context_tokens <= 6000


@pytest.mark.parametrize("backend", ["memory", "sqlite"])
def test_file_read_limit_is_scoped_and_legacy_unbounded_read_is_preserved(backend):
    engine = make_engine("sqlite:///:memory:")
    init_db(engine)
    store = (
        InMemoryVectorStore()
        if backend == "memory"
        else SqliteVectorStore(make_session_factory(engine))
    )
    records = [_record(1), _record(2), _record(3)]
    other = _record(0)
    other.metadata["kb_id"] = "other-kb"
    store.upsert(COLLECTION, [other, *records])
    store.upsert("other-collection", [_record(0)])
    try:
        assert [r.id for r in store.list_by_file(COLLECTION, "doc", kb_id=REF.kb_id, limit=2)] == [
            r.id for r in records[:2]
        ]
        assert len(store.list_by_file(COLLECTION, "doc", kb_id=REF.kb_id)) == 3
        with pytest.raises(ValueError, match="limit must be positive"):
            store.list_by_file(COLLECTION, "doc", kb_id=REF.kb_id, limit=0)
    finally:
        engine.dispose()
