const stateMessages = Object.freeze({
  IDLE: Object.freeze({ running: "准备检查本地开发环境" }),
  CHECKING_ENVIRONMENT: Object.freeze({
    running: "正在检查开发环境并同步后端依赖",
    success: "本地开发环境检查已通过",
  }),
  CHECKING_DATABASE: Object.freeze({
    running: "正在检查数据库，有更新时将自动备份并升级",
    success: "数据库已是当前代码的最新版本",
  }),
  STARTING_API: Object.freeze({
    running: "正在启动 API 服务",
    success: "API 服务进程已准备完成",
  }),
  WAITING_FOR_API: Object.freeze({
    running: "正在初始化 API 与本地模型，首次启动可能需要约两分钟",
    success: "API 服务已就绪",
  }),
  STARTING_WEB: Object.freeze({
    running: "正在启动 Web 开发服务",
    success: "Web 开发服务进程已准备完成",
  }),
  WAITING_FOR_WEB: Object.freeze({
    running: "正在等待 Web 页面",
    success: "Web 页面已就绪",
  }),
  READY: Object.freeze({ success: "开发环境已就绪，即将进入系统" }),
  ENVIRONMENT_ERROR: Object.freeze({ error: "本地开发环境不完整，请查看详细日志" }),
  MIGRATION_ERROR: Object.freeze({ error: "数据库版本检查或迁移失败，请查看详细日志" }),
  API_START_ERROR: Object.freeze({ error: "API 端口被占用或服务无法启动，请查看详细日志" }),
  API_TIMEOUT: Object.freeze({ error: "API 服务未能在规定时间内通过健康检查" }),
  WEB_START_ERROR: Object.freeze({ error: "Web 开发服务进程无法启动，请查看详细日志" }),
  WEB_TIMEOUT: Object.freeze({ error: "Web 页面未能在规定时间内准备完成" }),
});

export function localizedLauncherMessage(event) {
  if (event?.state === "ENVIRONMENT_ERROR" && event.service === "api") {
    return "后端依赖同步或聊天模块加载失败，请查看详细日志后重试";
  }
  return stateMessages[event?.state]?.[event?.status] ?? "开发环境状态异常，请查看详细日志";
}
