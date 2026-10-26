"""Code-authoritative Capability catalog and Batch 1 role compatibility map."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Final, Mapping

from app.domain.identity.models import UserRole


BUSINESS_ANALYTICS_CAPABILITY: Final[str] = "business.analytics.execute"
KNOWLEDGE_QUERY_CAPABILITY: Final[str] = "knowledge.query.execute"
SUPER_ADMIN_ROLE_KEY: Final[str] = "super_admin"
ALL_RESOURCE_QUERY_CAPABILITY: Final[str] = "authorization.resource.query_all"
AUDIT_READ_CAPABILITY: Final[str] = "system.audit.read"
BADCASE_READ_CAPABILITY: Final[str] = "system.badcase.read"
BADCASE_MANAGE_CAPABILITY: Final[str] = "system.badcase.manage"
REPORT_SCHEDULE_MANAGE_CAPABILITY: Final[str] = "report.schedule.manage"
REPORT_TEMPLATE_MANAGE_CAPABILITY: Final[str] = "report.template.manage"

# Existing MCP/content operations and maintenance only; never inherit new admin capabilities.
DEPLOYMENT_API_KEY_CAPABILITIES: Final[frozenset[str]] = frozenset(
    {
        "knowledge.kb.read",
        "knowledge.kb.manage",
        "system.platform.manage",
        "system.runtime.read",
        AUDIT_READ_CAPABILITY,
        BADCASE_READ_CAPABILITY,
    }
)


class CapabilityRiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass(frozen=True, slots=True)
class CapabilityDefinition:
    key: str
    module: str
    name: str
    description: str
    risk_level: CapabilityRiskLevel
    builtin: bool = True


def _capability(
    key: str,
    module: str,
    name: str,
    description: str,
    risk_level: CapabilityRiskLevel,
) -> CapabilityDefinition:
    return CapabilityDefinition(
        key=key,
        module=module,
        name=name,
        description=description,
        risk_level=risk_level,
    )


CAPABILITY_CATALOG: Final[tuple[CapabilityDefinition, ...]] = (
    _capability(
        "network.news.read",
        "network",
        "读取已批准外部资讯",
        "只读已批准资讯源；不授予自动部署、脚本或资料外发权限",
        CapabilityRiskLevel.MEDIUM,
    ),
    _capability(
        "model_access.read",
        "model_access",
        "查看模型连接",
        "查看脱敏模型配置与发布记录",
        CapabilityRiskLevel.MEDIUM,
    ),
    _capability(
        "model_access.manage",
        "model_access",
        "配置模型连接",
        "编辑连接、密钥与用途；不授予资料外发权",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "model_access.publish",
        "model_access",
        "启用模型配置",
        "显式发布、停用与回退模型版本",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "network.external_model.use",
        "network",
        "使用云端模型",
        "调用获准云端用途，仍检查资料版本许可",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "network.web_search.use",
        "network",
        "使用联网搜索",
        "搜索已准入关键词，不授予内部资料外发权",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "network.egress_grant.manage",
        "network",
        "审批资料外发",
        "设置具体资料版本、接收方及用途许可",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        ALL_RESOURCE_QUERY_CAPABILITY,
        "authorization",
        "超级管理员全部资源查询",
        "仅由显式超级管理员角色启用全部知识库及已登记数据库查询；不绕过审计、只读或证据校验",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "identity.user.read",
        "identity",
        "查看人员",
        "查看人员目录和账号状态",
        CapabilityRiskLevel.MEDIUM,
    ),
    _capability(
        "identity.user.create", "identity", "创建人员", "创建新的人员账号", CapabilityRiskLevel.HIGH
    ),
    _capability(
        "identity.user.edit", "identity", "编辑人员", "编辑人员基本资料", CapabilityRiskLevel.HIGH
    ),
    _capability(
        "identity.user.reset_password",
        "identity",
        "重置密码",
        "重置其他账号密码并撤销会话",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "identity.user.deactivate",
        "identity",
        "停用账号",
        "将 ACTIVE 账号停用",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "identity.user.reactivate",
        "identity",
        "启用账号",
        "重新启用 DISABLED 账号",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "identity.user.archive",
        "identity",
        "归档账号",
        "归档人员账号并撤销会话",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "identity.user.restore",
        "identity",
        "恢复账号",
        "将归档账号恢复为 DISABLED",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "identity.user.purge",
        "identity",
        "永久清除账号",
        "在零足迹复核后永久清除账号",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "identity.role.assign",
        "identity",
        "分配兼容角色",
        "修改账号的 admin/analyst/viewer 兼容角色",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "identity.department.read",
        "identity",
        "查看部门",
        "查看权威部门目录",
        CapabilityRiskLevel.MEDIUM,
    ),
    _capability(
        "identity.department.manage",
        "identity",
        "管理部门",
        "创建、编辑或停用权威部门",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "identity.department.assign",
        "identity",
        "分配主部门",
        "设置或清除人员的当前主部门",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "authorization.grant.read",
        "authorization",
        "查看资源授权",
        "查看现有知识库 QUERY Grant",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "authorization.grant.manage",
        "authorization",
        "管理资源授权",
        "修改现有知识库 QUERY Grant",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "knowledge.query.execute",
        "knowledge",
        "执行知识查询",
        "在 Resource Grant 范围内执行知识查询",
        CapabilityRiskLevel.MEDIUM,
    ),
    _capability(
        "knowledge.kb.read",
        "knowledge",
        "查看知识库",
        "查看当前账号被授权使用的知识库",
        CapabilityRiskLevel.MEDIUM,
    ),
    _capability(
        "knowledge.kb.manage",
        "knowledge",
        "管理知识库",
        "创建或维护知识库",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "knowledge.release.read",
        "knowledge",
        "查看发布",
        "查看知识库 Release",
        CapabilityRiskLevel.MEDIUM,
    ),
    _capability(
        "knowledge.release.manage",
        "knowledge",
        "管理发布",
        "构建或回滚知识库 Release",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "knowledge.release.publish",
        "knowledge",
        "发布知识库",
        "发布知识库 Release",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "knowledge.release.activate",
        "knowledge",
        "激活发布",
        "激活知识库 Release",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        BUSINESS_ANALYTICS_CAPABILITY,
        "business",
        "执行业务分析",
        "在服务端授权上下文限定的数据策略内执行描述性业务分析",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "system.platform.manage",
        "system",
        "平台管理兼容入口",
        "兼容现有 require_admin 管理入口；不授予业务资源",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "system.runtime.read",
        "system",
        "查看运行控制台",
        "查看运行、数据源、知识库运行健康和查询目录状态",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        AUDIT_READ_CAPABILITY,
        "system",
        "查看审计",
        "查看请求诊断、审计和证据链",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        BADCASE_READ_CAPABILITY,
        "system",
        "查看问题闭环",
        "查看 Bad Case、候选问题及其复核状态",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        BADCASE_MANAGE_CAPABILITY,
        "system",
        "管理问题闭环",
        "复核和推进 Bad Case",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "system.mapping.read", "system", "查看映射", "查看映射审查队列", CapabilityRiskLevel.HIGH
    ),
    _capability(
        "system.mapping.manage",
        "system",
        "管理映射",
        "确认或修改受治理映射",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "system.data_policy.read",
        "system",
        "查看数据策略",
        "查看行过滤和字段限制投影",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "system.entity_registry.read",
        "system",
        "查看实体注册表",
        "查看实体注册表和发布状态",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        "system.entity_registry.manage",
        "system",
        "管理实体注册表",
        "维护实体注册表",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "system.entity_registry.publish",
        "system",
        "发布实体注册表",
        "发布或激活实体注册表",
        CapabilityRiskLevel.CRITICAL,
    ),
    _capability(
        "report.generate", "report", "生成报告", "从已授权证据生成报告", CapabilityRiskLevel.MEDIUM
    ),
    _capability(
        "report.read", "report", "查看报告", "查看自己有权访问的报告", CapabilityRiskLevel.MEDIUM
    ),
    _capability(
        "report.export", "report", "导出报告", "导出自己有权访问的报告", CapabilityRiskLevel.HIGH
    ),
    _capability(
        REPORT_SCHEDULE_MANAGE_CAPABILITY,
        "report",
        "管理报告计划",
        "管理受治理报告的计划任务、收件人修订和运行操作",
        CapabilityRiskLevel.HIGH,
    ),
    _capability(
        REPORT_TEMPLATE_MANAGE_CAPABILITY,
        "report",
        "管理报告模板",
        "管理受治理标准报告定义及其发布版本",
        CapabilityRiskLevel.CRITICAL,
    ),
)


def _catalog_by_key() -> Mapping[str, CapabilityDefinition]:
    values = {item.key: item for item in CAPABILITY_CATALOG}
    if len(values) != len(CAPABILITY_CATALOG):  # pragma: no cover - import-time invariant
        raise RuntimeError("duplicate Capability key")
    return MappingProxyType(values)


CAPABILITY_BY_KEY: Final[Mapping[str, CapabilityDefinition]] = _catalog_by_key()

_VIEWER_CAPABILITIES = frozenset(
    {
        "knowledge.query.execute",
        "knowledge.kb.read",
        "network.external_model.use",
        "report.read",
        "report.export",
    }
)
_ANALYST_CAPABILITIES = _VIEWER_CAPABILITIES | frozenset(
    {BUSINESS_ANALYTICS_CAPABILITY, "report.generate"}
)

# Frozen Batch 2 compatibility snapshot. Adding a Capability to the catalog must
# never grant it to administrators implicitly; changing this set is an explicit
# authorization decision with its own migration/contract review.
ADMIN_CAPABILITY_KEYS_V1: Final[frozenset[str]] = frozenset(
    {
        "identity.user.read",
        "identity.user.create",
        "identity.user.edit",
        "identity.user.reset_password",
        "identity.user.deactivate",
        "identity.user.reactivate",
        "identity.user.archive",
        "identity.user.restore",
        "identity.user.purge",
        "identity.role.assign",
        "identity.department.read",
        "identity.department.manage",
        "identity.department.assign",
        "authorization.grant.read",
        "authorization.grant.manage",
        "knowledge.query.execute",
        "knowledge.kb.read",
        "knowledge.kb.manage",
        "knowledge.release.read",
        "knowledge.release.manage",
        "knowledge.release.publish",
        "knowledge.release.activate",
        BUSINESS_ANALYTICS_CAPABILITY,
        "system.platform.manage",
        "system.runtime.read",
        AUDIT_READ_CAPABILITY,
        BADCASE_READ_CAPABILITY,
        BADCASE_MANAGE_CAPABILITY,
        "system.mapping.read",
        "system.mapping.manage",
        "system.data_policy.read",
        "system.entity_registry.read",
        "system.entity_registry.manage",
        "system.entity_registry.publish",
        "report.generate",
        "report.read",
        "report.export",
    }
)

ROLE_CAPABILITY_KEYS: Final[Mapping[UserRole, frozenset[str]]] = MappingProxyType(
    {
        UserRole.ADMIN: ADMIN_CAPABILITY_KEYS_V1,
        UserRole.ANALYST: _ANALYST_CAPABILITIES,
        UserRole.VIEWER: _VIEWER_CAPABILITIES,
    }
)

# Deliberately separate from the frozen admin compatibility role. Existing
# administrator accounts gain nothing until this additional role is assigned.
SUPER_ADMIN_CAPABILITY_KEYS: Final[frozenset[str]] = ADMIN_CAPABILITY_KEYS_V1 | frozenset(
    {
        ALL_RESOURCE_QUERY_CAPABILITY,
        REPORT_SCHEDULE_MANAGE_CAPABILITY,
        REPORT_TEMPLATE_MANAGE_CAPABILITY,
    }
)

PLATFORM_MANAGEMENT_CAPABILITY: Final[str] = "system.platform.manage"


def is_registered_capability(key: str) -> bool:
    return key in CAPABILITY_BY_KEY


def capabilities_for_roles(role_keys: tuple[str, ...]) -> frozenset[str]:
    capabilities: set[str] = set()
    for role_key in role_keys:
        try:
            role = UserRole(role_key)
        except ValueError:
            continue
        capabilities.update(ROLE_CAPABILITY_KEYS[role])
    return frozenset(capabilities)


def platform_manager_role_values() -> frozenset[str]:
    return frozenset(
        role.value
        for role, capabilities in ROLE_CAPABILITY_KEYS.items()
        if PLATFORM_MANAGEMENT_CAPABILITY in capabilities
    )
