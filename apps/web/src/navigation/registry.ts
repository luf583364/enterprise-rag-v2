export type AppRole = "admin" | "analyst" | "viewer";
export type PrimaryNavigationIcon = "home" | "dialogue" | "knowledge" | "operations" | "governance";
export type ConsoleAreaId = "operations" | "governance";

export interface PrimaryNavigationItem {
  id: string;
  label: string;
  to: string;
  icon: PrimaryNavigationIcon;
  activePaths: string[];
  roles?: AppRole[];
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

export const primaryNavigationGroups: PrimaryNavigationGroup[] = [
  {
    id: "home",
    items: [
      {
        id: "home",
        label: "首页",
        to: "/",
        icon: "home",
        activePaths: ["/"],
      },
    ],
  },
  {
    id: "workspace",
    title: "工作区",
    items: [
      {
        id: "dialogue",
        label: "智能对话",
        to: "/dialogue",
        icon: "dialogue",
        activePaths: ["/dialogue", "/business"],
      },
      {
        id: "knowledge",
        label: "知识库",
        to: "/knowledge",
        icon: "knowledge",
        activePaths: ["/knowledge"],
      },
    ],
  },
  {
    id: "management",
    title: "管理",
    items: [
      {
        id: "operations",
        label: "运行与质量",
        to: "/admin/overview",
        icon: "operations",
        activePaths: ["/admin/overview", "/admin/traces", "/admin/bad-cases", "/admin/evaluations"],
        roles: ["admin"],
      },
      {
        id: "governance",
        label: "系统治理",
        to: "/admin/datasources",
        icon: "governance",
        activePaths: [
          "/admin/datasources",
          "/admin/knowledge-bases",
          "/admin/query-catalog",
          "/admin/users",
          "/admin/policies",
          "/admin/exports",
          "/admin/dictionaries",
          "/admin/model-config",
        ],
        roles: ["admin"],
      },
    ],
  },
];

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
          { id: "overview", label: "运行总览", to: "/admin/overview", icon: "home" },
          { id: "traces", label: "请求诊断", to: "/admin/traces", icon: "route" },
        ],
      },
      {
        title: "质量",
        items: [
          { id: "bad-cases", label: "问题闭环", to: "/admin/bad-cases", icon: "bug" },
          { id: "evaluations", label: "评测中心", to: "/admin/evaluations", icon: "flask" },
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
          { id: "datasources", label: "数据源", to: "/admin/datasources", icon: "database" },
          {
            id: "knowledge-runtime",
            label: "知识库运行状态",
            to: "/admin/knowledge-bases",
            icon: "book",
          },
          {
            id: "dictionaries",
            label: "数据字典",
            to: "/admin/dictionaries",
            icon: "dictionary",
          },
          {
            id: "query-catalog",
            label: "Query Catalog",
            to: "/admin/query-catalog",
            icon: "list",
          },
        ],
      },
      {
        title: "组织与权限",
        items: [
          { id: "users", label: "人员管理", to: "/admin/users", icon: "users" },
          { id: "policies", label: "权限策略", to: "/admin/policies", icon: "shield" },
        ],
      },
      {
        title: "模型与交付",
        items: [
          {
            id: "model-config",
            label: "模型配置",
            to: "/admin/model-config",
            icon: "settings",
          },
          { id: "exports", label: "报告导出", to: "/admin/exports", icon: "upload" },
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

export function primaryNavigationForRole(role?: string): PrimaryNavigationGroup[] {
  return primaryNavigationGroups
    .map((group) => ({
      ...group,
      items: group.items.filter(
        (item) => item.roles === undefined || item.roles.includes(role as AppRole),
      ),
    }))
    .filter((group) => group.items.length > 0);
}

export function isPrimaryNavigationActive(
  item: PrimaryNavigationItem,
  currentPath: string,
): boolean {
  return item.activePaths.some((path) =>
    path === "/" ? currentPath === "/" : currentPath === path || currentPath.startsWith(`${path}/`),
  );
}
