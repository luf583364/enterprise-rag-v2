"""Recognize only entire standalone PP property questions. No provider I/O."""

import re
from unicodedata import normalize

from app.domain.agent_run.material_lookup import (
    BASES,
    METRICS,
    PROPERTIES,
    MaterialFilters,
    MaterialPlan,
    MaterialRange,
    grade_variants,
)
from app.domain.agent_run.models import ContextPacket
from app.domain.query_routing.hashing import canonical_sha256
from app.domain.query_routing.query_envelope import QueryEnvelope

_NAMES = {normalize("NFKC", v[0]).replace(" ", "").upper(): k for k, v in PROPERTIES.items()} | {
    "熔体质量流动速率": "mfr",
    "熔融指数": "mfr",
}
_METRIC = "|".join(map(re.escape, _NAMES))
_BASE = "|".join(BASES)
_GRADE = r"(?:(?:PP[HRB]-)?[A-Z]{1,3}[0-9]{2,4}[A-Z]?)"
_ASK = rf"(?:的)?(?P<field>物性表?|物性数据|性能|{_METRIC})(?:是多少|多少|是什么)?"
_SINGLE = re.compile(
    rf"(?:帮我)?(?:查一下|查询|查看|查)?(?P<base>{_BASE})?(?P<grade>{_GRADE}){_ASK}"
)
_TARGET = rf"(?P<base>{_BASE})?(?P<grade>{_GRADE})"
_COMPARE = re.compile(
    rf"(?:对比|比较)(?P<grades>(?:(?:{_BASE})?{_GRADE}[和与、,]){{1,2}}(?:{_BASE})?{_GRADE})(?:{_ASK})?"
)
_RANGE = re.compile(
    rf"({_METRIC})(至少|不低于|不超过|至多|大于|小于|>=|<=|≥|≤|>|<)([0-9]{{1,12}}(?:\.[0-9]{{1,12}})?)(%|G/10MIN|MPA|KJ/M2)?"
)
_USE = re.compile(
    r"(?:推荐|适合|做|用于)?(透明容器|无纺布|家庭用品|食品包装膜|编织袋|家居用品)(?:用什么料|用料|的材料|材料)?"
)
_PROCESS = re.compile(r"(?:推荐)?(注塑|挤出|纺丝|纺粘|拉丝|薄壁注塑)(?:料|材料)")


def _filter(text: str) -> MaterialFilters | None:
    uses, processes, bases, exclude, ranges = [], [], [], [], []
    chunks = re.split("[,、;]", text)
    if len(chunks) > 12:
        return None
    for part in chunks:
        if m := _RANGE.fullmatch(part):
            name, op, value, unit = m.groups()
            key = _NAMES[name]
            if key not in METRICS:
                return None
            expected = METRICS[key][1]
            if unit and unit != normalize("NFKC", expected).upper():
                return None
            side = "min" if op in ("至少", "不低于", ">=", "≥", "大于", ">") else "max"
            args = {side: value}
            if op in ("大于", "小于", ">", "<"):
                args["open_" + side] = True
            ranges.append(MaterialRange(key=key, unit=expected, **args))
        elif m := _USE.fullmatch(part):
            uses.append(m[1])
        elif m := _PROCESS.fullmatch(part):
            processes.append(m[1])
        elif m := re.fullmatch(rf"(不要|排除|只看)?({_BASE})", part):
            (exclude if m[1] in ("不要", "排除") else bases).append(m[2])
        else:
            return None
    if not (uses or processes or ranges):
        return None
    return MaterialFilters(
        **{
            k: tuple(dict.fromkeys(v))
            for k, v in (
                ("bases", bases),
                ("excluded_bases", exclude),
                ("uses", uses),
                ("processes", processes),
                ("ranges", ranges),
            )
            if v
        }
    )


def route_material(envelope: QueryEnvelope, packet: ContextPacket) -> MaterialPlan | None:
    raw = envelope.query_input.raw_query
    network = getattr(envelope, "network_context", None)
    if (
        envelope.workspace_preference not in ("auto", "knowledge")
        or envelope.delivery_preference.mode != "answer"
        or envelope.requested_resources.selection_mode == "scoped"
        or (network is not None and network.answer_method != "intranet")
        or packet.query_plan.action != "pass_through"
        or packet.analysis_anchor is not None
        or packet.query_plan.relation_type != "standalone"
        or packet.query_plan.conversation_action != "new_question"
        or packet.envelope.request_id != envelope.request_context.request_id
        or packet.envelope.session_id != envelope.conversation_context.conversation_session_id
        or packet.envelope.raw_query != raw
        or len(raw) > 256
    ):
        return None
    text = re.sub(r"\s+", "", normalize("NFKC", raw)).replace("−", "-").rstrip("?。!").upper()
    if re.search(r"RD[0-9]{8,16}", text):
        return None
    explicit = text.startswith(("智能选材:", "选材:"))
    if explicit:
        text = text.split(":", 1)[1]
    grades, target_bases, fields = (), (), tuple(PROPERTIES)
    if match := _SINGLE.fullmatch(text) or _COMPARE.fullmatch(text):
        slots = match.groupdict()
        if not slots.get("field") and not explicit:
            return None
        targets = (
            re.findall(_TARGET, slots["grades"])
            if "grades" in slots
            else [(slots["base"], slots["grade"])]
        )
        if len(set(targets)) != len(targets):
            return None
        grades = tuple(grade for _, grade in targets)
        target_bases = tuple(base or None for base, _ in targets)
        if slots["field"] in _NAMES:
            fields = (_NAMES[slots["field"]],)
        filters = MaterialFilters(
            grades=tuple(dict.fromkeys(g for v in grades for g in grade_variants(v))),
            bases=tuple(dict.fromkeys(target_bases)) if all(target_bases) else None,
        )
        operation = "detail" if len(grades) == 1 else "compare"
    else:
        filters = _filter(text)
        if filters is None:
            return None
        operation = "search"
    return MaterialPlan(
        envelope_hash=canonical_sha256(envelope),
        operation=operation,
        fields=fields,
        grades=grades,
        target_bases=target_bases,
        filters=filters,
    )
