from app.domain.retrieval.quality import (
    PROSE_MIN_CHARS,
    TABLE_ROW_MIN_CHARS,
    QualityStats,
    filter_low_quality,
)
from app.infrastructure.vector.base import VectorRecord


def test_filter_low_quality_drops_tiny_and_normalized_duplicates():
    good_text = "Alpha Beta Gamma Delta is long enough."
    table_text = "company=新创碳谷; model=XC-12"
    records = [
        VectorRecord(id="tiny", text="x", metadata={"chunk_type": "prose"}),
        VectorRecord(id="good", text=good_text, metadata={"chunk_type": "prose"}),
        VectorRecord(
            id="good_dup", text="AlphaBetaGammaDeltaislongenough.", metadata={"chunk_type": "prose"}
        ),
        VectorRecord(id="row", text=table_text, metadata={"chunk_type": "table_row"}),
        VectorRecord(
            id="row_dup",
            text="company=新创碳谷;   model=XC-12",
            metadata={"chunk_type": "table_row"},
        ),
    ]

    kept, stats = filter_low_quality(records)

    assert PROSE_MIN_CHARS > TABLE_ROW_MIN_CHARS
    assert [record.id for record in kept] == ["good", "row"]
    assert stats == QualityStats(input=5, kept=2, dropped_tiny=1, dropped_dup=2)
    assert stats.to_dict() == {
        "input": 5,
        "kept": 2,
        "dropped_tiny": 1,
        "dropped_dup": 2,
    }
