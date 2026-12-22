"""Read published chat token limits from the fixed, anonymous BigModel overview."""

import re

from app.domain.network_policy.targets import DestinationPolicy


OVERVIEW_URL = "https://docs.bigmodel.cn/cn/guide/start/model-overview.md"
OVERVIEW_DESTINATION = DestinationPolicy(
    destination_id="glm-public-model-overview",
    destination_revision=1,
    display_name="智谱公开模型概览",
    network_mode="connected",
    base_url=OVERVIEW_URL,
)
_MODEL = re.compile(
    r"\[([A-Za-z0-9][A-Za-z0-9.-]{0,119})\]\((?:https://docs\.bigmodel\.cn)?/cn/guide/models/[^\s)]+\)"
)
_TOKENS = re.compile(r"([1-9]\d{0,8})([KM]?)", re.IGNORECASE)


def parse_chat_limits(document: bytes) -> dict[str, tuple[int, int]]:
    limits = {}
    conflicts = set()
    in_table = False
    for line in document.decode("utf-8").splitlines():
        line = line.lstrip(" >\t").strip()
        if not line.startswith("|"):
            in_table = False
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if cells[0] == "模型":
            in_table = cells == ["模型", "特点", "上下文", "最大输出"]
            continue
        if not in_table or len(cells) != 4:
            continue
        model = _MODEL.fullmatch(cells[0])
        context, output = (_TOKENS.fullmatch(cell) for cell in cells[2:])
        if not (model and context and output):
            continue
        units = {"": 1, "K": 1000, "M": 1_000_000}
        budgets = tuple(int(match[1]) * units[match[2].upper()] for match in (context, output))
        if budgets[0] <= budgets[1] or budgets[0] > 2**53 - 1:
            continue
        key = model[1].lower()
        if key in limits and limits[key] != budgets:
            conflicts.add(key)
        limits[key] = budgets
    return {key: value for key, value in limits.items() if key not in conflicts}
