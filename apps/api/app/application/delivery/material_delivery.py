"""Project admitted material facts through existing chat events only."""

from app.application.analysis.material_analysis import MaterialAnalysis
from app.domain.agent_run.material_lookup import PROPERTIES, Metric
from app.schemas.events import AnswerDeltaEvent, CitationsEvent, TableEvent

FAILURES = {
    "DENIED": "当前账号没有这项选材查询的授权，或所选资料已不可用。",
    "CHANGED": "物性目录或授权已更新，请重新查询。",
    "INVALID": "选材回执未通过核验，暂时无法提供物性数据。",
    "TIMEOUT": "智能选材查询超时，请稍后重试。",
    "NARROW": "候选资料较多，请增加基地或物性条件后重新查询。",
    "UNAVAILABLE": "智能选材服务或已发布目录暂不可用，请稍后重试。",
}


def _value(metric: Metric | None, *, detail: bool = False) -> str:
    if metric is None:
        return "未列出"
    sign = "" if metric.op == "=" else metric.op
    value = f"{sign}{metric.value}" + (f" {metric.unit}" if metric.unit != "—" else "")
    if detail:
        return "，".join(v for v in (value, metric.method, metric.condition) if v)
    return value


def material_events(analysis: MaterialAnalysis):
    facts = analysis.facts
    if analysis.outcome == "empty":
        message = "已发布的物性目录中没有符合本次条件的材料。"
    elif analysis.outcome == "incomplete":
        message = "部分牌号没有匹配的已发布资料，无法完成整组对比。请核对牌号。"
    elif analysis.outcome == "ambiguous":
        labels = "、".join(f"{r.base} {r.grade}" for r in facts)
        message = f"匹配到多条基地资料（{labels}），请指定基地和完整牌号后查询。"
    else:
        lines = []
        for fact in facts:
            values = "；".join(
                f"{PROPERTIES[key][0]} {_value(m, detail=True)}"
                for key, m in zip(analysis.fields, fact.measurements, strict=True)
            )
            if not values:
                values = "本次授权范围内没有已列出的物性值。"
            lines.append(f"{fact.base} {fact.grade}（手册第 {fact.citation.page} 页）\n{values}")
        message = "\n\n".join(lines)
    yield AnswerDeltaEvent(content=message)
    if len(facts) > 1 and analysis.outcome == "ok":
        yield TableEvent(
            table_name="已发布物性",
            columns=["基地", "牌号", *(PROPERTIES[k][0] for k in analysis.fields)],
            rows=[[f.base, f.grade, *(_value(m) for m in f.measurements)] for f in facts],
        )
    yield CitationsEvent(items=[f.citation for f in facts])
