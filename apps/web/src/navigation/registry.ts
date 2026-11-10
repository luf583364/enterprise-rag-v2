import type { CapabilityKey } from "@/types/identity";

export type PrimaryNavigationIcon =
  | "home"
  | "dialogue"
  | "knowledge"
  | "sales-bi"
  | "logistics-bi"
  | "foreign-trade"
  | "data-services"
  | "operations"
  | "organization"
  | "platform"
  | "exports"
  | "schedules"
  | "notifications";
export type ConsoleAreaId = "operations" | "governance";

export interface PrimaryNavigationItem {
  id: string;
  label: string;
  to: string;
  icon: PrimaryNavigationIcon;
  activePaths: string[];
  requiredAnyCapabilities?: CapabilityKey[];
  children?: ConsoleNavigationItem[];
}

export interface PrimaryNavigationGroup {
  id: string;
  title?: string;
  items: PrimaryNavigationItem[];
}

export interface ConsoleNavigationItem {
  id: string;
  label: string;
  to: string;
  icon: string;
  requiredAnyCapabilities: CapabilityKey[];
}

export interface ConsoleNavigationGroup {
  title: string;
  items: ConsoleNavigationItem[];
}

export interface ConsoleNavigationArea {
  id: ConsoleAreaId;
  label: string;
  eyebrow: string;
  rootPath: string;
  groups: ConsoleNavigationGroup[];
}

export interface ConsoleNavigationEntry extends ConsoleNavigationItem {
  area: ConsoleAreaId;
}

export const consoleNavigationAreas: Record<ConsoleAreaId, ConsoleNavigationArea> = {
  operations: {
    id: "operations",
    label: "运行与质量",
    eyebrow: "管理控制台",
    rootPath: "/admin/overview",
    groups: [
      {
        title: "运行",
        items: [
          {
            id: "overview",
            label: "运行总览",
            to: "/admin/overview",
            icon: "gauge",
            requiredAnyCapabilities: ["system.runtime.read"],
          },
          {
            id: "traces",
            label: "请求诊断",
            to: "/admin/traces",
            icon: "route",
            requiredAnyCapabilities: ["system.audit.read"],
          },
        ],
      },
      {
        title: "质量",
        items: [
          { id: "answer-feedback", label: "回答反馈", to: "/admin/answer-feedback",
            icon: "feedback", requiredAnyCapabilities: ["system.badcase.manage"] },
          {
            id: "bad-cases",
            label: "问题闭环",
            to: "/admin/bad-cases",
            icon: "bug",
            requiredAnyCapabilities: ["system.badcase.manage"],
          },
        ],
      },
    ],
  },
  governance: {
    id: "governance",
    label: "系统治理",
    eyebrow: "管理控制台",
    rootPath: "/admin/datasources",
    groups: [
      {
        title: "数据与知识",
        items: [
          {
            id: "data-services",
            label: "数据服务",
            to: "/admin/data-services",
            icon: "server",
            requiredAnyCapabilities: ["system.platform.manage"],
          },
          {
            id: "datasources",
            label: "数据源",
            to: "/admin/datasources",
            icon: "server",
            requiredAnyCapabilities: ["system.runtime.read"],
          },
          {
            id: "knowledge-runtime",
            label: "知识库运行健康",
            to: "/admin/knowledge-bases",
            icon: "library",
            requiredAnyCapabilities: ["system.runtime.read"],
          },
          {
            id: "dictionaries",
            label: "数据字典",
            to: "/admin/dictionaries",
            icon: "dictionary",
            requiredAnyCapabilities: ["system.entity_registry.read"],
          },
          {
            id: "query-catalog",
            label: "Query Catalog",
            to: "/admin/query-catalog",
            icon: "list-tree",
            requiredAnyCapabilities: ["system.data_policy.read", "authorization.grant.read"],
          },
        ],
      },
      {
        title: "组织与权限",
        items: [
          {
            id: "users",
            label: "人员管理",
            to: "/admin/users",
            icon: "user",
            requiredAnyCapabilities: ["identity.user.read"],
          },
          {
            id: "roles",
            label: "角色管理",
            to: "/admin/roles",
            icon: "badge-check",
            requiredAnyCapabilities: ["system.platform.manage"],
          },
          {
            id: "authorization-operations",
            label: "权限诊断",
            to: "/admin/authorization-operations",
            icon: "scan-search",
            requiredAnyCapabilities: ["authorization.grant.read"],
          },
          {
            id: "policies",
            label: "权限策略",
            to: "/admin/policies",
            icon: "shield-check",
            requiredAnyCapabilities: ["system.data_policy.read"],
          },
        ],
      },
      {
        title: "模型与交付",
        items: [
          {
            id: "managed-skills",
            label: "企业技能",
            to: "/admin/managed-skills",
            icon: "puzzle",
            requiredAnyCapabilities: ["system.runtime.read"],
          },
          {
            id: "model-config",
            label: "模型配置",
            to: "/admin/model-config",
            icon: "sliders-horizontal",
            requiredAnyCapabilities: ["model_access.read"],
          },
          {
            id: "exports",
            label: "报告导出",
            to: "/admin/exports",
            icon: "file-down",
            requiredAnyCapabilities: ["report.read", "report.export"],
          },
          {
            id: "report-schedules",
            label: "定时报告",
            to: "/admin/report-schedules",
            icon: "calendar-clock",
            requiredAnyCapabilities: ["report.schedule.manage"],
          },
          {
            id: "report-notifications",
            label: "报告通知",
            to: "/admin/report-notifications",
            icon: "bell",
            requiredAnyCapabilities: ["report.read"],
          },
        ],
      },
    ],
  },
};

export const allConsoleNavigationItems: ConsoleNavigationEntry[] = (
  Object.values(consoleNavigationAreas) as ConsoleNavigationArea[]
).flatMap((area) =>
  area.groups.flatMap((group) => group.items.map((item) => ({ ...item, area: area.id }))),
);

// Reuse the existing page definitions: regrouping the sidebar never grants access.
function consolePage(id: string): ConsoleNavigationEntry {
  const item = allConsoleNavigationItems.find((entry) => entry.id === id);
  if (!item) throw new Error(`Unknown navigation page: ${id}`);
  return item;
}

function reportLink(id: string, icon: PrimaryNavigationIcon): PrimaryNavigationItem {
  const item = consolePage(id);
  return { ...item, icon, activePaths: [item.to] };
}

function managementMenu(
  id: "operations" | "organization" | "platform",
  label: string,
  pageIds: string[],
): PrimaryNavigationItem {
  const children = pageIds.map(consolePage);
  return {
    id,
    label,
    icon: id,
    to: children[0].to,
    activePaths: children.map((item) => item.to),
    children,
  };
}

export const primaryNavigationGroups: PrimaryNavigationGroup[] = [
  {
    id: "workspace",
    title: "工作区",
    items: [
      { id: "home", label: "工作台", to: "/", icon: "home", activePaths: ["/"] },
      {
        id: "dialogue",
        label: "智能对话",
        to: "/dialogue",
        icon: "dialogue",
        activePaths: ["/dialogue", "/business"],
      },
    ],
  },
  {
    id: "knowledge-data",
    title: "知识与数据",
    items: [
      {
        id: "knowledge",
        label: "企业知识库",
        to: "/knowledge",
        icon: "knowledge",
        activePaths: ["/knowledge"],
      },
      {
        id: "sales-bi",
        label: "销售数据库",
        to: "/sales-bi",
        icon: "sales-bi",
        activePaths: ["/sales-bi"],
        requiredAnyCapabilities: ["business.analytics.execute"],
      },
      {
        id: "logistics-bi",
        label: "物流数据库",
        to: "/logistics-bi",
        icon: "logistics-bi",
        activePaths: ["/logistics-bi"],
        requiredAnyCapabilities: ["business.analytics.execute"],
      },
      {
        id: "foreign-trade",
        label: "外贸数据库",
        to: "/foreign-trade",
        icon: "foreign-trade",
        activePaths: ["/foreign-trade"],
        requiredAnyCapabilities: ["system.platform.manage"],
      },
    ],
  },
  {
    id: "reports",
    title: "报告中心",
    items: [
      reportLink("exports", "exports"),
      reportLink("report-schedules", "schedules"),
      reportLink("report-notifications", "notifications"),
    ],
  },
  {
    id: "management",
    title: "管理控制台",
    items: [
      {
        ...consolePage("data-services"),
        icon: "data-services",
        activePaths: ["/admin/data-services"],
      },
      managementMenu("operations", "运行与质量", [
        "overview",
        "traces",
        "answer-feedback",
        "bad-cases",
        "knowledge-runtime",
      ]),
      managementMenu("organization", "组织与权限", [
        "users",
        "roles",
        "policies",
        "authorization-operations",
      ]),
      managementMenu("platform", "平台配置", [
        "managed-skills",
        "datasources",
        "dictionaries",
        "query-catalog",
        "model-config",
      ]),
    ],
  },
];

export function primaryNavigationForCapabilities(
  capabilities: readonly CapabilityKey[],
): PrimaryNavigationGroup[] {
  return primaryNavigationGroups
    .map((group) => ({
      ...group,
      items: group.items.flatMap((item) => {
        if (!item.children) {
          return hasAnyCapability(capabilities, item.requiredAnyCapabilities) ? [item] : [];
        }
        const children = item.children.filter((child) =>
          hasAnyCapability(capabilities, child.requiredAnyCapabilities),
        );
        return children.length
          ? [
              {
                ...item,
                children,
                to: children[0].to,
                activePaths: children.map((child) => child.to),
              },
            ]
          : [];
      }),
    }))
    .filter((group) => group.items.length > 0);
}

export function consoleNavigationForCapabilities(
  area: ConsoleAreaId,
  capabilities: readonly CapabilityKey[],
): ConsoleNavigationArea {
  const navigation = consoleNavigationAreas[area];
  return {
    ...navigation,
    groups: navigation.groups
      .map((group) => ({
        ...group,
        items: group.items.filter((item) =>
          hasAnyCapability(capabilities, item.requiredAnyCapabilities),
        ),
      }))
      .filter((group) => group.items.length > 0),
  };
}

export function hasAnyCapability(
  capabilities: readonly CapabilityKey[],
  required?: readonly CapabilityKey[],
): boolean {
  return (
    required === undefined ||
    required.length === 0 ||
    required.some((key) => capabilities.includes(key))
  );
}

export function isPrimaryNavigationActive(
  item: PrimaryNavigationItem,
  currentPath: string,
): boolean {
  return item.activePaths.some((path) =>
    path === "/" ? currentPath === "/" : currentPath === path || currentPath.startsWith(`${path}/`),
  );
}
