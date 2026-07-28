from app.domain.context.agent import ConversationQueryAgent
from app.schemas.chat import ChatTurn


def test_agent_inherits_table_output_format_for_short_slot_followup() -> None:
    history = [
        ChatTurn(
            role="user",
            content="查询牌号 T03 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。",
        ),
        ChatTurn(role="assistant", content="已按表格输出 T03 记录。"),
    ]

    plan = ConversationQueryAgent().plan("y40呢", history, history)

    assert plan.action == "rewrite"
    assert plan.rule_hit == "deterministic_short_slot_followup"
    assert plan.effective_query == (
        "查询牌号 Y40 的订单/销售记录，输出成交方式、数量、销售单价、销售总额、采购单价、采购总额、交期。"
    )
    assert "inherited_output_format" in plan.reason_tags


def test_agent_keeps_short_slot_standalone_without_reusable_table_context() -> None:
    plan = ConversationQueryAgent().plan("Y40呢", [], [])

    assert plan.action == "pass_through"
    assert plan.rule_hit == "valid_db_slot"
    assert plan.effective_query == "Y40呢"
