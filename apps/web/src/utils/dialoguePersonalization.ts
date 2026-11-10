export interface DialoguePersonalizationInput {
  departmentName?: string | null;
  canUseKnowledge: boolean;
  canUseAnalytics: boolean;
}

const dialogueStarters = [
  { id: "knowledge", label: "查企业知识", prompt: "请查找关于【主题】的企业知识，概括要点并注明来源。",
    description: "制度、流程与企业资料",
    hint: "填写想了解的制度、流程或产品问题。" },
  { id: "attachment", label: "阅读文件", prompt: "请阅读我上传的文件，整理核心内容和需要进一步确认的问题。",
    description: "内容梳理与重点提取",
    hint: "先上传一份资料，再补充希望如何处理。" },
  { id: "analytics", label: "分析业务", prompt: "请分析【业务主题】在【时间范围】内的变化，说明数据来源与限制。",
    description: "业务提问与变化分析",
    hint: "补充业务主题和时间范围，再开始分析。" },
] as const;

export type DialogueStarter = (typeof dialogueStarters)[number];

export function getDialogueStarters(input: Pick<DialoguePersonalizationInput, "canUseKnowledge" | "canUseAnalytics">): DialogueStarter[] {
  return dialogueStarters.filter(item => item.id === "attachment" ||
    (item.id === "knowledge" && input.canUseKnowledge) || (item.id === "analytics" && input.canUseAnalytics));
}

export interface DialoguePersonalization {
  railDescription: string;
  eyebrow: string;
  title: string;
  subtitle: string;
  placeholder: string;
  scopeLabel: string;
  scopeValue: string;
  routeLabel: string;
  routeValue: string;
  scopeNote: string;
}

export function buildDialoguePersonalization(
  input: DialoguePersonalizationInput,
): DialoguePersonalization {
  const departmentName = normalizeDepartmentName(input.departmentName);
  const departmentPrefix = departmentName ? `${departmentName} · ` : "";

  if (input.canUseKnowledge && input.canUseAnalytics) {
    return {
      railDescription: `${departmentPrefix}知识查询与业务分析`,
      eyebrow: "AUTHORIZED BUSINESS & KNOWLEDGE WORKSPACE",
      title: departmentName ? `围绕${departmentName}工作开始提问` : "从一个工作问题开始",
      subtitle:
        "可使用当前账号已开放的经营数据能力与已授权企业知识；系统会根据问题自动选择处理路径。",
      placeholder: "输入业务指标、知识问题或其他工作问题...",
      scopeLabel: "可用范围",
      scopeValue: "业务能力与已授权知识",
      routeLabel: "处理方式",
      routeValue: "系统按问题自动选择",
      scopeNote: "实际数据、知识来源与限制以每次响应中的授权说明为准。",
    };
  }

  if (input.canUseAnalytics) {
    return {
      railDescription: `${departmentPrefix}业务查询与描述性分析`,
      eyebrow: "AUTHORIZED BUSINESS WORKSPACE",
      title: departmentName ? `围绕${departmentName}业务开始提问` : "从一个业务问题开始",
      subtitle:
        "可使用当前账号已开放的经营数据查询与描述性分析能力，结果会按问题动态呈现。",
      placeholder: "输入指标、时间范围或其他业务问题...",
      scopeLabel: "数据范围",
      scopeValue: "由当前账号授权决定",
      routeLabel: "数据新鲜度",
      routeValue: "提交问题后显示",
      scopeNote: "实际数据来源、指标口径与限制以每次分析响应中的说明为准。",
    };
  }

  if (input.canUseKnowledge) {
    return {
      railDescription: `${departmentPrefix}已授权知识查询`,
      eyebrow: "AUTHORIZED KNOWLEDGE WORKSPACE",
      title: departmentName ? `从${departmentName}已授权知识开始` : "从已授权企业知识开始",
      subtitle:
        "可查询当前账号获授权且已发布的企业知识；系统会根据问题自动选择可访问的知识库。",
      placeholder: "输入想了解的知识问题，或上传资料开始...",
      scopeLabel: "可用范围",
      scopeValue: "当前账号已授权知识",
      routeLabel: "检索方式",
      routeValue: "系统自动选择知识库",
      scopeNote: "不会检索当前账号未获授权或尚未发布的知识内容。",
    };
  }

  return {
    railDescription: `${departmentPrefix}智能问答`,
    eyebrow: "AUTHORIZED WORKSPACE",
    title: departmentName ? `${departmentName}工作台` : "智能工作台",
    subtitle: "当前账号尚未开放知识查询或经营分析能力，请联系管理员核对角色与资源授权。",
    placeholder: "输入问题...",
    scopeLabel: "可用范围",
    scopeValue: "尚未开放",
    routeLabel: "处理状态",
    routeValue: "等待管理员授权",
    scopeNote: "能力与资源授权生效后，页面会自动显示对应的使用指引。",
  };
}

function normalizeDepartmentName(value?: string | null): string {
  return String(value ?? "").trim();
}
