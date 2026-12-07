import { localizedLauncherMessage } from "./presentation.mjs";

const phases = [
  "CHECKING_ENVIRONMENT",
  "CHECKING_DATABASE",
  "STARTING_API",
  "WAITING_FOR_API",
  "STARTING_WEB",
  "WAITING_FOR_WEB",
  "READY",
];

const errorPhase = {
  ENVIRONMENT_ERROR: "CHECKING_ENVIRONMENT",
  MIGRATION_ERROR: "CHECKING_DATABASE",
  API_START_ERROR: "STARTING_API",
  API_TIMEOUT: "WAITING_FOR_API",
  WEB_START_ERROR: "STARTING_WEB",
  WEB_TIMEOUT: "WAITING_FOR_WEB",
};

const title = document.querySelector("#status-title");
const message = document.querySelector("#status-message");
const badge = document.querySelector("#status-badge");
const progressBar = document.querySelector("#progress-bar");
const phaseElements = [...document.querySelectorAll("#phase-list li")];
const apiStatus = document.querySelector("#api-status");
const webStatus = document.querySelector("#web-status");
const errorPanel = document.querySelector("#error-panel");
const errorMessage = document.querySelector("#error-message");
const buttons = [...document.querySelectorAll("[data-action]")];
const backgroundOptions = document.querySelectorAll("[data-background]");
const backgroundKey = "dhe.launcher-background";

function applyBackground(background) {
  document.body.classList.toggle("has-gradient", background === "gradient");
  for (const option of backgroundOptions) {
    option.setAttribute("aria-pressed", String(option.dataset.background === background));
  }
}

try {
  applyBackground(window.localStorage.getItem(backgroundKey) === "gradient" ? "gradient" : "white");
} catch {
  applyBackground("white");
}

for (const option of backgroundOptions) {
  option.addEventListener("click", () => {
    const background = option.dataset.background;
    applyBackground(background);
    try {
      window.localStorage.setItem(backgroundKey, background);
    } catch {
      // Keep the selection usable when storage is unavailable.
    }
  });
}

window.dheDesktop.onLauncherEvent((event) => render(event));

for (const button of buttons) {
  button.addEventListener("click", async () => {
    const action = button.dataset.action;
    setButtonsDisabled(true);
    try {
      if (action === "logs") await window.dheDesktop.openLogs();
      else if (action === "project") await window.dheDesktop.openProject();
      else await window.dheDesktop.retry(action);
    } catch {
      errorPanel.hidden = false;
      errorMessage.textContent = "操作未完成，请查看详细日志。";
    } finally {
      if (["logs", "project"].includes(action)) setButtonsDisabled(false);
    }
  });
}

function render(event) {
  const isError = event.status === "error";
  const currentState = isError ? errorPhase[event.state] ?? "CHECKING_ENVIRONMENT" : event.state;
  const currentIndex = Math.max(phases.indexOf(currentState), 0);

  title.textContent = headingFor(event);
  message.textContent = localizedLauncherMessage(event);
  badge.textContent = isError ? "需要处理" : event.state === "READY" ? "已就绪" : "进行中";
  badge.className = `status-badge ${isError ? "is-error" : event.state === "READY" ? "is-success" : "is-running"}`;
  progressBar.style.width = `${event.state === "READY" ? 100 : Math.max(5, (currentIndex / (phases.length - 1)) * 100)}%`;

  phaseElements.forEach((element, index) => {
    element.classList.remove("is-active", "is-complete", "is-error");
    if (event.state === "READY" || index < currentIndex) element.classList.add("is-complete");
    else if (index === currentIndex) element.classList.add(isError ? "is-error" : "is-active");
  });

  renderServiceStatus(apiStatus, apiServiceState(event, currentIndex));
  renderServiceStatus(webStatus, webServiceState(event, currentIndex));
  errorPanel.hidden = !isError;
  if (isError) errorMessage.textContent = localizedLauncherMessage(event);
  setButtonsDisabled(false);
}

function headingFor(event) {
  if (event.status === "error") return "开发环境启动遇到问题";
  const headings = {
    IDLE: "正在准备开发环境",
    CHECKING_ENVIRONMENT: "正在检查开发环境",
    CHECKING_DATABASE: "正在检查数据库版本",
    STARTING_API: "正在启动 API 服务",
    WAITING_FOR_API: "正在等待 API 健康检查",
    STARTING_WEB: "正在启动 Web 开发服务",
    WAITING_FOR_WEB: "正在等待 Web 页面",
    READY: "开发环境已就绪",
  };
  return headings[event.state] ?? "正在准备开发环境";
}

function apiServiceState(event, currentIndex) {
  if (["API_START_ERROR", "API_TIMEOUT"].includes(event.state)) return "error";
  if (event.state === "READY" || currentIndex >= phases.indexOf("STARTING_WEB")) return "success";
  if (currentIndex >= phases.indexOf("STARTING_API")) return "running";
  return "pending";
}

function webServiceState(event, currentIndex) {
  if (["WEB_START_ERROR", "WEB_TIMEOUT"].includes(event.state)) return "error";
  if (event.state === "READY") return "success";
  if (currentIndex >= phases.indexOf("STARTING_WEB")) return "running";
  return "pending";
}

function renderServiceStatus(element, state) {
  const labels = { pending: "等待中", running: "检查中", success: "已就绪", error: "异常" };
  element.textContent = labels[state];
  element.className = `service-status is-${state}`;
}

function setButtonsDisabled(disabled) {
  for (const button of buttons) button.disabled = disabled;
}
