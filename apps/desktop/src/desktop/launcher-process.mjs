import { spawn } from "node:child_process";
import path from "node:path";
import readline from "node:readline";

import { fallbackErrorEvent, LauncherEventSequence, parseLauncherLine } from "../launcher/protocol.mjs";

export class LauncherProcessError extends Error {
  constructor(event, cause) {
    super(event?.message || "开发环境启动失败", { cause });
    this.name = "LauncherProcessError";
    this.event = event ?? fallbackErrorEvent("ENVIRONMENT_ERROR", this.message);
  }
}

export function startLauncherProcess({ repoRoot, onEvent, onLog, restartApi = false, environment = process.env }) {
  const scriptPath = path.join(repoRoot, "start-dev.ps1");
  const powershellPath = path.join(
    environment.SystemRoot || "C:\\Windows",
    "System32",
    "WindowsPowerShell",
    "v1.0",
    "powershell.exe",
  );
  const child = spawn(
    powershellPath,
    [
      "-NoProfile",
      "-ExecutionPolicy",
      "Bypass",
      "-File",
      scriptPath,
      "-LauncherMode",
      "-StructuredOutput",
      "-NoBrowser",
      ...(restartApi ? ["-RestartApi"] : []),
    ],
    {
      cwd: repoRoot,
      env: { ...environment },
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    },
  );

  let lastEvent = null;
  let readySeen = false;
  let settled = false;
  let exitDrainTimer = null;
  const eventSequence = new LauncherEventSequence();

  const completion = new Promise((resolve, reject) => {
    const stdout = readline.createInterface({ input: child.stdout });
    const stderr = readline.createInterface({ input: child.stderr });

    stdout.on("line", (line) => {
      onLog?.("stdout", redactLogLine(line));
      let event;
      try {
        event = parseLauncherLine(line);
        if (event) eventSequence.accept(event);
      } catch (error) {
        lastEvent = fallbackErrorEvent("ENVIRONMENT_ERROR", "启动器返回了无效的结构化状态");
        onEvent?.(lastEvent);
        child.kill();
        return;
      }
      if (!event) return;
      lastEvent = event;
      readySeen ||= event.state === "READY" && event.status === "success";
      onEvent?.(event);
    });

    stderr.on("line", (line) => onLog?.("stderr", redactLogLine(line)));

    child.once("error", (error) => {
      if (settled) return;
      settled = true;
      reject(
        new LauncherProcessError(
          fallbackErrorEvent("ENVIRONMENT_ERROR", "无法启动 PowerShell 开发环境协调进程"),
          error,
        ),
      );
    });

    function finish(code) {
      clearTimeout(exitDrainTimer);
      stdout.close();
      stderr.close();
      child.stdout.destroy();
      child.stderr.destroy();
      if (settled) return;
      settled = true;
      if (code === 0 && readySeen) {
        resolve({ ready: true, event: lastEvent });
        return;
      }
      const event =
        lastEvent?.status === "error"
          ? lastEvent
          : fallbackErrorEvent("ENVIRONMENT_ERROR", `开发环境协调进程退出（代码 ${code ?? "未知"}）`);
      reject(new LauncherProcessError(event));
    }

    child.once("close", finish);
    child.once("exit", (code) => {
      // Windows service descendants can retain inherited pipe handles after
      // PowerShell exits. Allow final output to drain, then release the pipes.
      // Success still requires both exit code zero and the validated READY event.
      exitDrainTimer = setTimeout(() => finish(code), 1000);
    });
  });

  return {
    completion,
    cancel() {
      if (!settled && !child.killed) child.kill();
    },
  };
}

export function redactLogLine(line) {
  return String(line ?? "")
    .replace(
      /(["']?)(password|cookie|token|authorization|access_token|refresh_token)\1\s*[:=]\s*(?:[Bb]earer\s+)?(?:"(?:\\.|[^"])*"|'(?:\\.|[^'])*'|[^\s,;&#]+)/giu,
      "$2=[REDACTED]",
    )
    .replace(/\bBearer\s+[A-Za-z0-9._~+/-]+=*/giu, "Bearer [REDACTED]")
    .replace(/([?&](?:access_token|refresh_token|token)=)[^&#\s]+/giu, "$1[REDACTED]")
    .slice(0, 4000);
}
