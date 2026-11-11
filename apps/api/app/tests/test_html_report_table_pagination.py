from __future__ import annotations

import pytest

from app.application.reporting.report_render_service import ReportRenderService
from app.domain.reporting.render_model import RenderTable
from app.infrastructure.reporting.html_renderer import _dimension_sections, _narrative_view
from app.tests._report_export_fixtures import sample_snapshot


def _table(
    index: int,
    *,
    title: str | None = None,
    row_count: int = 1,
) -> RenderTable:
    return RenderTable(
        table_id=f"frozen-table-{index}",
        title=title or f"冻结视图 {index}",
        columns=["metric"],
        rows=[[f"{index}-{row}"] for row in range(row_count)],
        total_rows=row_count,
    )


@pytest.mark.parametrize("table_count", [8, 12])
def test_dimension_sections_page_every_frozen_table_once(table_count: int) -> None:
    tables = tuple(_table(index) for index in range(table_count))

    sections = _dimension_sections((), tables, narratives={})

    rendered_ids = [table.table_id for section in sections for table in section.tables]
    assert rendered_ids == [table.table_id for table in tables]
    assert len(rendered_ids) == len(set(rendered_ids))
    assert all(len(section.tables) <= 2 for section in sections)
    assert sections[0].key == "structure"
    assert sections[0].title == "结构与分布"
    assert [section.key for section in sections] == [
        "structure",
        *(f"structure_{page}" for page in range(2, table_count // 2 + 1)),
    ]


def test_dimension_sections_keep_legacy_two_table_page_shape() -> None:
    tables = (_table(0), _table(1))

    sections = _dimension_sections((), tables, narratives={})

    assert len(sections) == 1
    assert sections[0].key == "structure"
    assert sections[0].title == "结构与分布"
    assert sections[0].tables == tables


def test_narrative_view_keeps_overflow_trend_tables_exactly_once() -> None:
    tables = tuple(
        _table(
            index,
            title=("月度趋势" if index % 4 == 2 else f"比较视图 {index}"),
        )
        for index in range(12)
    )
    model = (
        ReportRenderService()
        .build(sample_snapshot())
        .model_copy(update={"charts": [], "tables": list(tables)})
    )

    view = _narrative_view(model, chart_views=[], tables=tables, max_kpis=6)

    rendered_ids = [table.table_id for table in view.trend_tables]
    rendered_ids.extend(
        table.table_id for section in view.dimension_sections for table in section.tables
    )
    assert len(view.trend_tables) == 1
    assert set(rendered_ids) == {table.table_id for table in tables}
    assert len(rendered_ids) == len(set(rendered_ids)) == len(tables)
    assert all(len(section.tables) <= 2 for section in view.dimension_sections)


def test_two_twelve_row_tables_get_separate_pages_with_complete_page_plan() -> None:
    tables = (_table(0, row_count=12), _table(1, row_count=12))
    model = (
        ReportRenderService()
        .build(sample_snapshot())
        .model_copy(update={"charts": [], "tables": list(tables)})
    )

    view = _narrative_view(model, chart_views=[], tables=tables, max_kpis=6)

    assert [len(section.tables) for section in view.dimension_sections] == [1, 1]
    assert [section.key for section in view.dimension_sections] == ["structure", "structure_2"]
    assert [table.table_id for section in view.dimension_sections for table in section.tables] == [
        table.table_id for table in tables
    ]
    assert list(view.page_numbers) == [
        "cover",
        "executive",
        "performance",
        "structure",
        "structure_2",
        "governance",
    ]
    assert view.page_count == len(view.page_numbers) == 6
