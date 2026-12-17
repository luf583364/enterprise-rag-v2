import type { BusinessExecutionStatus } from "@shared/business";
import type { SupervisorTaskStateProjectionV1 } from "@shared/events";

export const CLIENT_STREAM_STOPPED = "client_stream_stopped";

const documentEgress = {
  title: "资料未通过外发许可检查",
  hint: "请管理员核对本次问题及历史引用涉及的文档版本、处理目的和模型接收方是否与外发许可一致。",
};
const accessReasons = new Map([
  ["egress_source_denied", documentEgress],
  ["ATTACHMENT_SOURCE_EGRESS_DENIED", documentEgress],
  ["KNOWLEDGE_SEMANTIC_SOURCE_EGRESS_DENIED", documentEgress],
  ["source_version_changed", {
    title: "资料版本已变化", hint: "请重新选择当前版本的资料。需要外发时，请管理员核对该版本的用途和接收方许可。",
  }],
  ["network_permission_denied", {
    title: "当前账号未获准使用此回答方式", hint: "请选择账号可用的回答方式，或请管理员核对该方式的使用权限。",
  }],
  ["source_not_readable", {
    title: "当前无法读取所选资料", hint: "请确认来源仍可访问，并请资料负责人核对当前账号的读取权限。",
  }],
  ["GOAL_KNOWLEDGE_ACCESS_OR_LINEAGE_INVALID", {
    title: "未能核实资料范围或版本", hint: "请确认所选文档仍可访问，并请管理员核对知识库发布版本和本次检索范围。",
  }],
]);

export function refusedGoalCodes(state?: SupervisorTaskStateProjectionV1 | null): string[] {
  return state?.goals.flatMap(goal => goal.status === "refused" && goal.reason_code ? [goal.reason_code] : []) ?? [];
}

export function isPermissionDenial(code: unknown): boolean {
  return code === "permission_denied" || code === "GOAL_EXECUTION_PERMISSION_DENIED" || code === "governed_database_access_denied";
}

export function accessRecovery(status: BusinessExecutionStatus | undefined, codes: readonly string[]) {
  for (const code of codes) {
    const reason = accessReasons.get(code);
    if (reason) return reason;
  }
  if (status === "permission_denied" || codes.some(isPermissionDenial)) {
    return { title: "当前账号业务权限不足", hint: "请联系管理员核对本次业务操作所需的权限。重新发送不会自动获得授权。" };
  }
}

const reasons: Record<string, { title: string; hint: string }> = {
  LF_ANALYTICS_PERIOD_OUTSIDE_SOURCE_COVERAGE: {
    title: "数据源未覆盖所选期间",
    hint: "如需查询这个期间，请联系数据负责人确认可用的历史来源。",
  },
  LF_ANALYTICS_PREFLIGHT_TIMEOUT: {
    title: "业务数据源预检超时",
    hint: "未取得统计结果。稍后可以重试，持续超时请将请求编号提供给管理员。",
  },
  [CLIENT_STREAM_STOPPED]: {
    title: "已停止本次回答",
    hint: "已显示的内容可能不完整。你可以补充要求后重新发送，待发送的提问会继续保留。",
  },
  stream_incomplete: {
    title: "连接中断，结果待确认",
    hint: "已收到的内容已保留。请先刷新会话确认原任务结果，避免重复执行；处理详情可查看已记录的过程。",
  },
  stream_timeout: {
    title: "连接长时间没有返回新数据",
    hint: "已停止等待，本次结果尚未确认。已收到的内容已保留，请先刷新会话确认原任务结果，避免重复执行。",
  },
  GOVERNED_ANALYTICS_CONTRACT_INVALID: {
    title: "业务分析接口校验未通过",
    hint: "请求或数据的接口一致性校验失败，本次未生成结果。请联系管理员核对接口版本与授权绑定；重复发送相同问题不能修复此问题。",
  },
  RETRIEVAL_TIMEOUT: {
    title: "这次查找资料超时了",
    hint: "尚未取得完整资料。可以稍后重试，或缩小资料范围后再查。",
  },
  RETRIEVAL_BACKEND_UNAVAILABLE: {
    title: "资料检索服务暂时不可用",
    hint: "这次没有取得可核对的资料，请稍后重试。持续失败时可将请求编号提供给管理员。",
  },
  SEMANTIC_REPLY_UNAVAILABLE: {
    title: "这条补充暂时没有处理成功",
    hint: "原任务和已确认条件仍保留，可以重发这条补充。",
  },
  QUERY_HISTORY_SELECTION_UNAVAILABLE: {
    title: "这次暂时没有接上前面的对话",
    hint: "可以重发这条问题，或在问题里说明指的是哪项资料。无需重新开始整个会话。",
  },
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
  const access = accessRecovery(status, codes);
  if (access) return access;
  for (const code of codes) {
    if (Object.prototype.hasOwnProperty.call(reasons, code)) return reasons[code];
  }
  if (codes.includes("MULTI_GOAL_EXECUTION_REFUSED") || codes.includes("AGENT_DELIVERY_REFUSED")) {
    return { title: "本次请求未能完成", hint: "请在处理详情中查看未完成的任务。若原因不明，请将请求编号提供给管理员。" };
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
      return { generic: true, title: "这次回答没有完成", hint: "你可以检查条件后重新发送。若仍无法完成，请打开处理详情，将请求编号提供给管理员。" };
  }
}
