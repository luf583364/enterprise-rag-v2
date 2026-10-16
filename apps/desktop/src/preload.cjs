const { contextBridge, ipcRenderer } = require("electron");

const allowedActions = new Set(["check", "restart"]);

if (process.isMainFrame && globalThis.location?.origin === "http://127.0.0.1:5173") {
  contextBridge.exposeInMainWorld("dheScreenCapture", Object.freeze({
    capture: () => ipcRenderer.invoke("desktop:capture-screenshot"),
  }));
}

if (process.isMainFrame && globalThis.location?.protocol === "file:") {
  contextBridge.exposeInMainWorld(
    "dheDesktop",
    Object.freeze({
    onLauncherEvent(callback) {
      if (typeof callback !== "function") throw new TypeError("callback must be a function");
      const listener = (_event, payload) => callback(payload);
      ipcRenderer.on("launcher:status", listener);
      return () => ipcRenderer.removeListener("launcher:status", listener);
    },
    retry(action) {
      if (!allowedActions.has(action)) return Promise.reject(new Error("invalid launcher action"));
      return ipcRenderer.invoke("launcher:retry", action);
    },
    openLogs() {
      return ipcRenderer.invoke("launcher:open-logs");
    },
    openProject() {
      return ipcRenderer.invoke("launcher:open-project");
    },
    }),
  );
}
