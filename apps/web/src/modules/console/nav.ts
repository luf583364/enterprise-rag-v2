export interface NavItem { label: string; to: string; icon: string; ready?: boolean; }
export interface NavGroup { title: string; items: NavItem[]; }

export const navGroups: NavGroup[] = [
  {
    title: "工作台",
    items: [
      { label: "总览", to: "/admin/overview", icon: "home" },
      { label: "线上 Trace", to: "/admin/traces", icon: "route" },
      { label: "Bad Case", to: "/admin/bad-cases", icon: "bug" },
      { label: "数据集", to: "/admin/datasets", icon: "layers" },
      { label: "实验评测", to: "/admin/experiments", icon: "flask", ready: true },
      { label: "Release 管理", to: "/admin/releases", icon: "rocket", ready: true },
    ],
  },
  {
    title: "知识与资源",
    items: [
      { label: "数据源", to: "/admin/datasources", icon: "database", ready: true },
      { label: "知识库", to: "/admin/knowledge-bases", icon: "book", ready: true },
      { label: "文档与版本", to: "/admin/documents", icon: "file", ready: true },
      { label: "索引版本", to: "/admin/indexes", icon: "box", ready: true },
      { label: "Query Catalog", to: "/admin/query-catalog", icon: "list", ready: true },
    ],
  },
  {
    title: "分析与优化",
    items: [
      { label: "检索效果分析", to: "/admin/retrieval-analysis", icon: "gauge", ready: true },
      { label: "检索测试", to: "/admin/retrieval-debug", icon: "search", ready: true },
      { label: "模型参数实验", to: "/admin/model-experiments", icon: "flask", ready: true },
      { label: "交付预览", to: "/admin/delivery-preview", icon: "file", ready: true },
    ],
  },
  {
    title: "治理与安全",
    items: [
      { label: "人员管理", to: "/admin/users", icon: "users", ready: true },
      { label: "权限策略", to: "/admin/policies", icon: "shield", ready: true },
      { label: "审计日志", to: "/admin/audit", icon: "scroll", ready: true },
      { label: "外部导出", to: "/admin/exports", icon: "upload", ready: true },
      { label: "系统设置", to: "/admin/settings", icon: "settings", ready: true },
    ],
  },
];

export const allNavItems: NavItem[] = navGroups.flatMap((group) => group.items);
