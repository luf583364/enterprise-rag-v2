import type { BusinessExecutionStatus } from "@shared/business";

const reasons: Record<string, { title: string; hint: string }> = {
  RECORD_ORDER_DATE_FIELD_MISSING: {
    title: "资料缺少订单/销售日期",
    hint: "请由资料负责人补齐真实业务日期，或提供已获授权且包含该日期的资料。交期和文件名日期不能代替。",
  },
  RECORD_ORDER_DATE_FIELD_AMBIGUOUS: {
    title: "资料的业务日期口径不明确",
    hint: "请由资料负责人确认用于筛选的订单/销售日期字段，再继续查询。",
  },
  RECORD_ORDER_DATE_VALUE_INVALID: {
    title: "资料中的业务日期无法使用",
    hint: "请由资料负责人核对缺失或无法解析的订单/销售日期，修正后再查询。",
  },
  RECORD_REQUESTED_FIELDS_UNAVAILABLE: {
    title: "资料未包含所需字段",
    hint: "请核对所需字段与已授权资料的覆盖范围；系统不会自行省略字段或补造数值。",
  },
  RECORD_TABLE_BINDING_AMBIGUOUS: {
    title: "记录来源需要确认",
    hint: "请补充要查询的具体文档或业务范围，系统会重新核对授权。",
  },
  DOCUMENT_BUSINESS_DATE_UNKNOWN: {
    title: "资料业务日期尚未审核",
    hint: "请由资料负责人审核业务生效日期。补充查询时间不能替代资料日期审核。",
  },
};

/** Presentation of published outcomes only; never selects a route or retries a request. */
export function messageRecovery(status: BusinessExecutionStatus | undefined, codes: readonly string[] = []) {
  if (status === "permission_denied" || codes.some(code => ["permission_denied",
    "network_permission_denied", "GOAL_EXECUTION_PERMISSION_DENIED", "egress_source_denied"].includes(code))) {
    return { title: "当前账号权限不足", hint: "请联系管理员核对所需的业务权限与资料许可；重新发送不会自动获得授权。" };
  }
  for (const code of codes) {
    if (Object.prototype.hasOwnProperty.call(reasons, code)) return reasons[code];
  }
  switch (status) {
    case "no_data":
      return { title: "当前条件下没有匹配记录", hint: "请核对查询条件与已授权资料的覆盖范围；没有匹配记录不代表资料缺失或服务故障。" };
    case "capability_not_ready":
      return { title: "该查询能力尚未开放", hint: "请联系管理员确认当前支持的任务范围；系统不会静默换用其它查询方式。" };
    case "source_binding_not_ready":
      return { title: "业务数据源尚未绑定", hint: "请联系管理员完成该任务的数据源绑定，再继续查询。" };
    case "source_unavailable":
      return { title: "数据源暂时无法访问", hint: "请确认数据服务恢复后再发送，已显示的部分内容不能视为完整结果。" };
    default:
      return { title: "本次处理未完成", hint: "请先查看处理详情确认失败阶段；条件和服务状态核对后，再决定是否重新发送。" };
  }
}
