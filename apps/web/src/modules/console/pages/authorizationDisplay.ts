import type {
  AccessReviewCategory,
  AccessReviewFinding,
  AccessReviewSeverity,
} from "@/modules/console/api/types";

interface FindingDisplayCopy {
  title: string;
  summary: string;
  action: string;
}

const PROTOCOL_LABELS: Readonly<Record<string, string>> = {
  BLOCKER: "阻断",
  HIGH: "高风险",
  WARNING: "警告",
  INFO: "信息",
  SECURITY: "安全",
  DATA_GOVERNANCE: "数据治理",
  LEGACY_COMPATIBILITY: "兼容性遗留",
  EXPIRY: "有效期",
  OPERATIONAL: "运营",
  READY: "已就绪",
  NOT_READY: "未就绪",
  LOADING: "加载中",
  ALLOW: "允许",
  DENY: "拒绝",
  AVAILABLE: "可用",
  UNAVAILABLE: "不可用",
  ACTIVE: "启用",
  DISABLED: "停用",
  ARCHIVED: "已归档",
  NOT_FOUND: "未找到",
  legacy: "兼容模式",
  shadow: "影子模式",
  enforce: "强制模式",
  KNOWLEDGE_BASE: "知识库",
  DATABASE_SOURCE: "数据库来源",
  DATA_QUERY_RULE: "数据查询规则",
  SOURCE_NOT_AUTHORIZED: "数据来源未授权",
  RULE_NOT_AUTHORIZED: "查询规则未授权",
  DATA_QUERY_RULE_DISABLED: "查询规则已停用",
  DATA_QUERY_RULE_NOT_READY: "查询规则未就绪",
  DATA_QUERY_RULE_DEFINITION_CONFLICT: "规则定义待确认",
  RULE_GRANT_EXPIRED: "规则授权已到期",
  RULE_GRANT_NOT_STARTED: "规则授权尚未生效",
  RULE_GRANT_REVOKED: "规则授权已撤销",
  RULE_GRANT_INACTIVE: "规则授权未启用",
  SOURCE_GRANT_EXPIRED: "来源授权已到期",
  SOURCE_GRANT_NOT_STARTED: "来源授权尚未生效",
  SOURCE_GRANT_REVOKED: "来源授权已撤销",
  SOURCE_GRANT_INACTIVE: "来源授权未启用",
  DATABASE_SOURCE_NOT_REGISTERED: "数据库来源未登记",
  DATABASE_SOURCE_DISABLED: "数据库来源未启用",
  SUPER_ADMIN_ROLE: "超级管理员角色",
  DIRECT_USER_GRANT: "个人授权",
  DEPARTMENT_GRANT: "部门授权",
  ORGANIZATION_GRANT: "组织授权",
  QUERY: "查询",
  FUNCTION_NOT_ALLOWED: "功能权限不允许",
  RESOURCE_NOT_AUTHORIZED: "资源未授权",
  AUTHORIZED_BUT_UNAVAILABLE: "已授权但资源不可用",
  LEGACY_ORGANIZATION_GRANT: "使用了旧版组织授权",
  ORGANIZATION_POLICY_UNRESOLVED: "组织授权策略未明确",
  REQUIRES_BUSINESS_DECISION: "需要业务负责人决策",
  KNOWLEDGE_BASE_AVAILABILITY_UNAVAILABLE: "知识库可用性信息不可用",
  MEMBERSHIP_INACTIVE: "成员关系未启用",
  MEMBERSHIP_ACCESS_DISABLED: "成员访问已禁用",
  MEMBERSHIP_NOT_STARTED: "成员关系尚未生效",
  MEMBERSHIP_EXPIRED: "成员关系已过期",
  DEPARTMENT_NOT_FOUND: "未找到部门",
  DEPARTMENT_DISABLED: "部门已停用",
};

const FINDING_COPY: Readonly<Record<string, FindingDisplayCopy>> = {
  ORGANIZATION_POLICY_UNRESOLVED: {
    title: "组织授权策略未明确",
    summary: "有效的 V1 组织授权尚未确定对应的 V2 主体语义。",
    action: "进入强制模式前，需由负责人批准组织授权处理方案。",
  },
  ACTIVE_USER_WITHOUT_DEPARTMENT: {
    title: "活跃用户缺少部门归属",
    summary: "活跃用户当前没有有效的部门成员关系。",
    action: "检查标准部门归属及其有效期。",
  },
  ACTIVE_USER_WITHOUT_V2_RESOURCE: {
    title: "活跃用户缺少 V2 资源",
    summary: "活跃用户当前没有有效的 V2 知识库查询权限。",
    action: "检查正式的部门或用户授权，不要推断组织级权限。",
  },
  LEGACY_ONLY_RESOURCE_ACCESS: {
    title: "仅旧版可访问资源",
    summary: "V1 组织授权可能允许访问，但 V2 尚未建模。",
    action: "明确组织授权策略，不要自动复制或重新解释现有授权。",
  },
  ARCHIVED_USER_WITH_ACTIVE_RELATIONSHIPS: {
    title: "已归档用户仍有关联关系",
    summary: "已归档用户仍保留授权关系历史，但这些关系不会生效。",
    action: "除非已批准的保留策略要求清理，否则继续保留历史记录。",
  },
  DIRECT_USER_GRANT: {
    title: "用户直接授权",
    summary: "有效的用户直接授权属于例外授权来源。",
    action: "复核业务必要性和有效期。",
  },
  EXPIRED_GRANT: {
    title: "已过期授权",
    summary: "已过期授权作为正常授权历史保留。",
    action: "不自动删除；仅在保留策略要求时进行复核。",
  },
  DIRECT_USER_GRANT_EXPIRING: {
    title: "用户直接授权即将到期",
    summary: "用户直接授权将在审查窗口内到期。",
    action: "确认延期、替代或到期处理方案。",
  },
  MEMBERSHIP_ACCESS_DISABLED: {
    title: "成员访问已禁用",
    summary: "当前有效的成员关系被排除在 V2 授权资格之外。",
    action: "确认禁用访问是否符合预期。",
  },
  MEMBERSHIP_EXPIRING: {
    title: "成员关系即将到期",
    summary: "成员关系将在审查窗口内到期。",
    action: "确认延期、重新分配或到期处理方案。",
  },
  USER_WITHOUT_EFFECTIVE_ROLE: {
    title: "活跃用户缺少有效角色",
    summary: "活跃用户没有有效的正式角色分配。",
    action: "检查角色生命周期和必需的内置基础角色。",
  },
  CUSTOM_ROLE_UNUSED: {
    title: "未使用的自定义角色",
    summary: "自定义角色没有任何分配历史。",
    action: "确认是否继续保留该未使用角色。",
  },
  DISABLED_ROLE_WITH_ASSIGNMENTS: {
    title: "已停用角色仍有分配记录",
    summary: "已停用角色保留分配历史且当前不生效。",
    action: "保留历史，或按独立审批流程复核清理。",
  },
  UNKNOWN_CAPABILITY_BINDING: {
    title: "未知能力绑定",
    summary: "角色绑定的能力不在代码权威目录中。",
    action: "通过已批准的 RBAC 变更移除或正式登记该绑定。",
  },
  PLATFORM_MANAGER: {
    title: "平台管理员",
    summary: "活跃用户拥有平台管理能力，但该能力不授予知识库访问权限。",
    action: "将平台管理覆盖与资源授权分开复核。",
  },
  HIGH_RISK_CAPABILITY_HOLDER: {
    title: "高风险能力持有者",
    summary: "活跃用户拥有一项或多项高风险能力。",
    action: "通过正式 RBAC 管理流程复核特权访问。",
  },
  SINGLE_PLATFORM_MANAGER: {
    title: "单一平台管理员",
    summary: "当前仅有一名生效的平台管理员。",
    action: "复核运营连续性；系统允许保留一个永久锚点。",
  },
  GRANT_WITH_NO_EFFECTIVE_SUBJECTS: {
    title: "授权没有有效主体",
    summary: "部门授权没有符合条件且允许访问的有效成员。",
    action: "复核部门成员资格或该授权的持续必要性。",
  },
  RESOURCE_WITH_NO_EFFECTIVE_USERS: {
    title: "资源没有有效用户",
    summary: "已授权知识库当前没有生效的 V2 使用者。",
    action: "复核该资源授权是否仍有必要。",
  },
  AUTHORIZED_RESOURCE_UNAVAILABLE: {
    title: "已授权资源不可用",
    summary: "已获 V2 授权的知识库当前无法供运行时使用。",
    action: "恢复有效的已发布版本，或复核该授权。",
  },
};

const SEVERITIES: readonly AccessReviewSeverity[] = ["BLOCKER", "HIGH", "WARNING", "INFO"];
const CATEGORIES: readonly AccessReviewCategory[] = [
  "SECURITY",
  "DATA_GOVERNANCE",
  "LEGACY_COMPATIBILITY",
  "EXPIRY",
  "OPERATIONAL",
];

export const SEVERITY_OPTIONS = [
  { label: "全部", value: "" },
  ...SEVERITIES.map((value) => ({ label: displayProtocolValue(value), value })),
];

export const CATEGORY_OPTIONS = [
  { label: "全部", value: "" },
  ...CATEGORIES.map((value) => ({ label: displayProtocolValue(value), value })),
];

export function displayProtocolValue(value: string | null | undefined): string {
  if (!value) return "—";
  return PROTOCOL_LABELS[value] ?? value;
}

export function findingTitle(code: string): string {
  return FINDING_COPY[code]?.title ?? code;
}

export function findingSummary(finding: AccessReviewFinding): string {
  return FINDING_COPY[finding.code]?.summary ?? finding.summary;
}

export function findingAction(finding: AccessReviewFinding): string {
  return FINDING_COPY[finding.code]?.action ?? finding.recommended_action;
}
