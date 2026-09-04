import fs from "node:fs";
import path from "node:path";

export function createRuntimeLogSession({ repositoryRoot, now = new Date(), processId = process.pid }) {
  const sessionId = `${formatSessionTimestamp(now)}-${processId}`;
  const directory = path.join(repositoryRoot, "logs", "desktop-runtime", sessionId);
  const logFilePath = path.join(directory, "launcher.log");
  const manifestPath = path.join(directory, "session.json");

  fs.mkdirSync(directory, { recursive: true });
  fs.writeFileSync(
    manifestPath,
    `${JSON.stringify(
      {
        version: 1,
        session_id: sessionId,
        started_at: now.toISOString(),
        launcher_log: "launcher.log",
        service_logs: {
          api_stdout: "api.stdout.log",
          api_stderr: "api.stderr.log",
          web_stdout: "web.stdout.log",
          web_stderr: "web.stderr.log",
        },
        action_audit_directory: path.relative(directory, path.join(repositoryRoot, "logs", "query_log")),
      },
      null,
      2,
    )}\n`,
    "utf8",
  );

  return Object.freeze({ directory, logFilePath, manifestPath, sessionId });
}

function formatSessionTimestamp(now) {
  return now.toISOString().replace(/[-:]/gu, "").replace(/\.\d{3}Z$/u, "Z");
}
