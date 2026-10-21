import fs from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

import { app, BrowserWindow, desktopCapturer, ipcMain, Menu, screen, session, shell } from "electron";
import { registerScreenCapture } from "./desktop/screen-capture.mjs";

import { redactLogLine, startLauncherProcess } from "./desktop/launcher-process.mjs";
import { attachTextContextMenu } from "./desktop/context-menu.mjs";
import {
  classifyNavigation,
  DEFAULT_WEB_ORIGIN,
  DEFAULT_WEB_URL,
  isTrustedLauncherUrl,
} from "./desktop/navigation.mjs";
import { MIN_WINDOW_BOUNDS, restoreWindowBounds } from "./desktop/window-state.mjs";
import { createRuntimeLogSession } from "./desktop/runtime-log.mjs";
import { fallbackErrorEvent } from "./launcher/protocol.mjs";

const sourceDirectory = path.dirname(fileURLToPath(import.meta.url));
const repositoryRoot = path.resolve(sourceDirectory, "..", "..", "..");
const launcherPage = path.join(sourceDirectory, "launcher", "index.html");
const launcherPageUrl = pathToFileURL(launcherPage).href;
const preloadPath = path.join(sourceDirectory, "preload.cjs");
const windowIcon = path.join(
  repositoryRoot,
  "apps",
  "web",
  "public",
  "dhe-launcher-transparent.ico",
);
const isDevelopment = !app.isPackaged;

let mainWindow = null;
let activeLaunch = null;
let launchPending = false;
let launcherVisible = false;
let lastEvent = Object.freeze({
  version: 1,
  state: "IDLE",
  status: "running",
  message: "Preparing the development environment.",
  service: null,
  errorCode: null,
  timestamp: new Date().toISOString(),
  metadata: Object.freeze({}),
});
let logFilePath = "";
let runtimeLogDirectory = "";
let windowStatePath = "";

const hasSingleInstanceLock = app.requestSingleInstanceLock();
if (!hasSingleInstanceLock) app.quit();

app.on("second-instance", () => {
  if (!mainWindow) return;
  if (mainWindow.isMinimized()) mainWindow.restore();
  mainWindow.show();
  mainWindow.focus();
});

app.whenReady().then(async () => {
  app.setAppUserModelId("com.dhe.enterprise-rag-v2.desktop-dev");
  initializeRuntimePaths();
  configureSessionSecurity();
  configureApplicationMenu();
  registerIpcHandlers();
  await createMainWindow();
  await showLauncher(lastEvent);
  void startEnvironment("initial");
});

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    void createMainWindow().then(() => showLauncher(lastEvent));
  }
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  activeLaunch?.cancel();
  activeLaunch = null;
});

function initializeRuntimePaths() {
  const runtimeLogSession = createRuntimeLogSession({ repositoryRoot });
  runtimeLogDirectory = runtimeLogSession.directory;
  logFilePath = runtimeLogSession.logFilePath;
  windowStatePath = path.join(app.getPath("userData"), "window-state.json");
  appendLog("desktop", `Desktop launcher started at ${new Date().toISOString()}`);
  appendLog("desktop", `Runtime log session: ${runtimeLogDirectory}`);
}

async function createMainWindow() {
  const savedState = readJsonFile(windowStatePath);
  const workAreas = screen.getAllDisplays().map(({ workArea }) => workArea);
  const bounds = restoreWindowBounds(savedState?.bounds, workAreas);

  mainWindow = new BrowserWindow({
    ...bounds,
    minWidth: MIN_WINDOW_BOUNDS.width,
    minHeight: MIN_WINDOW_BOUNDS.height,
    show: false,
    backgroundColor: "#f7f5ef",
    title: "DHE 企业知识中枢 · 开发版",
    icon: windowIcon,
    autoHideMenuBar: true,
    webPreferences: {
      preload: preloadPath,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      devTools: isDevelopment,
    },
  });

  if (savedState?.maximized) mainWindow.maximize();
  attachNavigationGuards(mainWindow);
  attachTextContextMenu(mainWindow, Menu);

  mainWindow.on("close", persistWindowState);
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
  mainWindow.webContents.on("will-attach-webview", (event) => event.preventDefault());
}

function configureSessionSecurity() {
  session.defaultSession.setPermissionRequestHandler((_webContents, _permission, callback) => {
    callback(false);
  });
  session.defaultSession.setPermissionCheckHandler(() => false);
}

function configureApplicationMenu() {
  const template = [
    {
      label: "应用",
      submenu: [{ role: "reload", label: "刷新" }, { type: "separator" }, { role: "quit", label: "退出" }],
    },
  ];
  if (isDevelopment) {
    template.push({
      label: "开发",
      submenu: [
        { role: "forceReload", label: "强制刷新" },
        { role: "toggleDevTools", label: "开发者工具", accelerator: "Ctrl+Shift+I" },
      ],
    });
  }
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

function attachNavigationGuards(window) {
  const guardNavigation = (event, url, openExternal) => {
    const classification = classifyNavigation(url, DEFAULT_WEB_ORIGIN);
    if (classification === "internal") return;
    event.preventDefault();
    if (openExternal && classification === "external") void shell.openExternal(url);
  };

  window.webContents.on("will-navigate", (event, url) => guardNavigation(event, url, true));
  window.webContents.on("will-redirect", (event, url) => guardNavigation(event, url, false));

  window.webContents.setWindowOpenHandler(({ url }) => {
    if (classifyNavigation(url, DEFAULT_WEB_ORIGIN) === "external") void shell.openExternal(url);
    return { action: "deny" };
  });
}

function registerIpcHandlers() {
  registerScreenCapture(ipcMain, { getWindow: () => mainWindow, desktopCapturer, screen, Menu });
  ipcMain.handle("launcher:retry", async (event, action) => {
    assertTrustedSender(event);
    if (!["check", "restart"].includes(action)) throw new Error("invalid launcher action");
    if (activeLaunch || launchPending) return { accepted: false, reason: "busy" };
    void startEnvironment(action);
    return { accepted: true };
  });
  ipcMain.handle("launcher:open-logs", async (event) => {
    assertTrustedSender(event);
    shell.showItemInFolder(logFilePath);
    return true;
  });
  ipcMain.handle("launcher:open-project", async (event) => {
    assertTrustedSender(event);
    const result = await shell.openPath(repositoryRoot);
    if (result) throw new Error("project directory could not be opened");
    return true;
  });
}

function assertTrustedSender(event) {
  const sender = event.sender;
  const senderFrame = event.senderFrame;
  if (
    !mainWindow ||
    mainWindow.isDestroyed() ||
    sender.id !== mainWindow.webContents.id ||
    !senderFrame ||
    senderFrame !== sender.mainFrame ||
    !isTrustedLauncherUrl(senderFrame.url, launcherPageUrl) ||
    !launcherVisible
  ) {
    throw new Error("untrusted IPC sender");
  }
}

async function startEnvironment(reason) {
  if (activeLaunch || launchPending || !mainWindow) return;
  launchPending = true;
  let launch = null;
  try {
    appendLog("desktop", `Starting environment flow: ${reason}`);
    await showLauncher({
      version: 1,
      state: "IDLE",
      status: "running",
      message: reason === "initial" ? "准备检查开发环境" : "正在重新检查开发环境",
      service: null,
      errorCode: null,
      timestamp: new Date().toISOString(),
      metadata: {},
    });
    if (!mainWindow) return;
    launch = startLauncherProcess({
      repoRoot: repositoryRoot,
      // Opening the development desktop is an explicit request for the current
      // worktree. Restart the verified repository-owned API so backend edits
      // cannot be hidden behind a healthy but stale process.
      restartApi: true,
      environment: { ...process.env, DHE_RUNTIME_LOG_DIR: runtimeLogDirectory },
      onEvent: (event) => publishLauncherEvent(event),
      onLog: (stream, line) => appendLog(stream, line),
    });
    activeLaunch = launch;
  } catch (error) {
    await showLauncher(fallbackErrorEvent("ENVIRONMENT_ERROR", error?.message));
    return;
  } finally {
    launchPending = false;
  }

  try {
    await launch.completion;
    await captureValidationScreenshot("launcher-ready.png");
    await loadWebApplication();
  } catch (error) {
    const event = error?.event ?? fallbackErrorEvent("ENVIRONMENT_ERROR", error?.message);
    await showLauncher(event);
  } finally {
    if (activeLaunch === launch) activeLaunch = null;
  }
}

async function showLauncher(event) {
  if (!mainWindow) return;
  lastEvent = event;
  launcherVisible = true;
  const currentUrl = mainWindow.webContents.getURL();
  if (!isTrustedLauncherUrl(currentUrl, launcherPageUrl)) {
    await mainWindow.loadFile(launcherPage);
  }
  mainWindow.show();
  mainWindow.focus();
  publishLauncherEvent(event);
}

function publishLauncherEvent(event) {
  lastEvent = event;
  if (!mainWindow || mainWindow.isDestroyed() || !launcherVisible) return;
  mainWindow.webContents.send("launcher:status", event);
}

async function loadWebApplication() {
  if (!mainWindow) return;
  await delay(validationReadyDelay());
  launcherVisible = false;
  try {
    await mainWindow.loadURL(DEFAULT_WEB_URL);
    mainWindow.show();
    await captureValidationScreenshot("desktop-main-window.png");
  } catch (error) {
    appendLog("desktop", `Web load failed: ${error?.message ?? "unknown error"}`);
    await showLauncher(
      fallbackErrorEvent("WEB_TIMEOUT", "Web 服务已启动，但桌面主窗口无法加载页面"),
    );
  }
}

function persistWindowState() {
  if (!mainWindow || !windowStatePath) return;
  const state = {
    bounds: mainWindow.getNormalBounds(),
    maximized: mainWindow.isMaximized(),
  };
  try {
    fs.writeFileSync(windowStatePath, JSON.stringify(state, null, 2), "utf8");
  } catch (error) {
    appendLog("desktop", `Window state save failed: ${error?.message ?? "unknown error"}`);
  }
}

function readJsonFile(filePath) {
  try {
    return JSON.parse(fs.readFileSync(filePath, "utf8"));
  } catch {
    return null;
  }
}

function appendLog(stream, line) {
  if (!logFilePath) return;
  const normalized = redactLogLine(String(line ?? "").replace(/[\r\n]+/gu, " "));
  const entry = `${new Date().toISOString()} [${stream}] ${normalized}\n`;
  try {
    fs.appendFileSync(logFilePath, entry, "utf8");
  } catch (error) {
    console.error(`[DHE][log-write-error] ${error?.message ?? "unknown error"}`);
    return;
  }
  console.log(`[DHE][${stream}] ${normalized}`);
}

async function captureValidationScreenshot(fileName) {
  const screenshotDirectory = process.env.DHE_DESKTOP_SCREENSHOT_DIR;
  if (!isDevelopment || !screenshotDirectory || !mainWindow) return;
  fs.mkdirSync(screenshotDirectory, { recursive: true });
  const image = await mainWindow.webContents.capturePage();
  fs.writeFileSync(path.join(screenshotDirectory, fileName), image.toPNG());
}

function validationReadyDelay() {
  if (!isDevelopment) return 500;
  const configured = Number(process.env.DHE_DESKTOP_READY_DELAY_MS);
  return Number.isFinite(configured) ? Math.min(Math.max(configured, 0), 10_000) : 650;
}

function delay(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}
