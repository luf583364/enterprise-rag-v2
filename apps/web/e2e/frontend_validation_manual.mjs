import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const DEBUG_URL = process.env.CHROME_DEBUG_URL ?? "http://127.0.0.1:9224";
const APP_URL = process.env.FRONTEND_VALIDATION_URL ?? "http://127.0.0.1:5174";
const OUTPUT_DIR = path.resolve(
  process.cwd(),
  "../../docs/reports/business-workspace/screenshots/frontend-validation",
);

await mkdir(OUTPUT_DIR, { recursive: true });
const targets = await fetch(`${DEBUG_URL}/json/list`).then((response) => response.json());
const target = targets.find((item) => item.type === "page");
if (!target?.webSocketDebuggerUrl) throw new Error("No debuggable Chrome page found");

const cdp = await createCdpClient(target.webSocketDebuggerUrl);
await cdp.send("Page.enable");
await cdp.send("Runtime.enable");
await setViewport(cdp, 1600, 1000, 1);
await navigate(cdp, `${APP_URL}/login`);
await evaluate(
  cdp,
  `sessionStorage.setItem("v2_api_key", "frontend-validation"); location.href = ${JSON.stringify(`${APP_URL}/dialogue`)}`,
);
await waitForSelector(cdp, ".agentos-empty");
await capture(cdp, "dialogue-empty.png");

const cases = [];
for (const testCase of [
  { id: "kpi", query: "2025年12月销售额是多少？", expected: ["¥33,775.89", "Smoke · 测试数据"] },
  { id: "trend", query: "查看最近12个月销售额趋势", expected: ["2025-01", "27887.51"] },
  { id: "ranking", query: "销售额最高的10个客户", expected: ["C010", "35087.18"] },
  { id: "distribution", query: "查看各区域销售占比", expected: ["East", "11726.80", "34.72"] },
  { id: "lookup", query: "查一下订单 SM2024010001", expected: ["订单查询", "SM2024010001"] },
  { id: "causal", query: "为什么销售额下降？", expected: ["不对变化原因作因果判断"] },
  { id: "no_data", query: "查一下订单 RD1731801090025", expected: ["未查询到数据"] },
  { id: "capability", query: "生成销售月报", expected: ["能力尚未开放"] },
  { id: "source_unavailable", query: "全部销售数量是多少？", expected: ["数据源暂不可用"] },
]) {
  const result = await submitQuestion(cdp, testCase.query, testCase.expected);
  cases.push({ ...testCase, ...result });
  if (testCase.id === "distribution") await capture(cdp, "dialogue-analytics.png");
  if (testCase.id === "lookup") await capture(cdp, "dialogue-lookup.png");
  if (testCase.id === "source_unavailable") await capture(cdp, "dialogue-errors.png");
}

const diagnostics = await evaluate(
  cdp,
  `(() => {
    const panels = Array.from(document.querySelectorAll(".debug-panel"));
    const latest = panels.at(-1);
    return {
      panelCount: panels.length,
      hasEndpoint: latest?.innerText.includes("/api/business/analytics") ?? false,
      hasHttp: latest?.innerText.includes("200") ?? false,
      hasRawResponse: latest?.innerText.includes("查看原始响应") ?? false,
      localStorageBusinessKeys: Object.keys(localStorage).filter((key) => key.includes("business")),
    };
  })()`,
  true,
);

await setViewport(cdp, 390, 844, 1);
await capture(cdp, "dialogue-mobile.png");
await setViewport(cdp, 1600, 1000, 1);

await navigate(cdp, `${APP_URL}/qa`);
await waitForSelector(cdp, ".chat-page");
const qaRegression = await evaluate(
  cdp,
  `({ path: location.pathname, hasChatPage: Boolean(document.querySelector(".chat-page")) })`,
  true,
);

const evidence = { appUrl: APP_URL, cases, diagnostics, qaRegression };
await writeFile(
  path.join(OUTPUT_DIR, "manual-evidence.json"),
  `${JSON.stringify(evidence, null, 2)}\n`,
  "utf8",
);
await cdp.close();
console.log(JSON.stringify(evidence, null, 2));

async function submitQuestion(cdp, query, expected) {
  const previousCount = await evaluate(
    cdp,
    'document.querySelectorAll(".business-message").length',
    true,
  );
  await evaluate(
    cdp,
    `(() => {
      const input = document.querySelector(".dialogue-composer textarea");
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
      setter.call(input, ${JSON.stringify(query)});
      input.dispatchEvent(new Event("input", { bubbles: true }));
    })()`,
  );
  await wait(50);
  await evaluate(cdp, 'document.querySelector(".dialogue-composer form").requestSubmit()');
  const expression = expected
    .map((value) => `text.includes(${JSON.stringify(value)})`)
    .join(" && ");
  await waitForExpression(
    cdp,
    `(() => {
      const messages = document.querySelectorAll(".business-message");
      const text = messages[messages.length - 1]?.innerText ?? "";
      return messages.length > ${previousCount} && ${expression};
    })()`,
    20000,
  );
  return await evaluate(
    cdp,
    `(() => {
      const message = Array.from(document.querySelectorAll(".business-message")).at(-1);
      const context = document.querySelector(".context-panel")?.innerText ?? "";
      const debugValues = Array.from(message?.querySelectorAll(".debug-panel dd") ?? []);
      return {
        status: message?.dataset.status,
        requestId: debugValues[0]?.textContent ?? "",
        endpoint: debugValues
          .find((node) => node.textContent.startsWith("/api/"))?.textContent ?? "",
        contextVisible: context.includes("本次分析上下文"),
      };
    })()`,
    true,
  );
}

async function createCdpClient(url) {
  const socket = new WebSocket(url);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  let sequence = 0;
  const pending = new Map();
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(String(event.data));
    if (!message.id) return;
    const callbacks = pending.get(message.id);
    if (!callbacks) return;
    pending.delete(message.id);
    if (message.error) callbacks.reject(new Error(message.error.message));
    else callbacks.resolve(message.result);
  });
  return {
    send(method, params = {}) {
      const id = ++sequence;
      return new Promise((resolve, reject) => {
        pending.set(id, { resolve, reject });
        socket.send(JSON.stringify({ id, method, params }));
      });
    },
    close() {
      socket.close();
    },
  };
}

async function navigate(cdp, url) {
  await cdp.send("Page.navigate", { url });
  await waitForExpression(cdp, "document.readyState === 'complete'");
}

async function setViewport(cdp, width, height, deviceScaleFactor) {
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width,
    height,
    deviceScaleFactor,
    mobile: width < 600,
  });
  await wait(150);
}

async function waitForSelector(cdp, selector, timeout = 10000) {
  await waitForExpression(cdp, `Boolean(document.querySelector(${JSON.stringify(selector)}))`, timeout);
}

async function waitForExpression(cdp, expression, timeout = 10000) {
  const result = await evaluate(
    cdp,
    `(async () => {
      const started = Date.now();
      while (!(${expression})) {
        if (Date.now() - started > ${timeout}) throw new Error("Timed out");
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
      return true;
    })()`,
    true,
    true,
  );
  if (!result) throw new Error(`Timed out waiting for ${expression}`);
}

async function evaluate(cdp, expression, returnByValue = false, awaitPromise = false) {
  const response = await cdp.send("Runtime.evaluate", {
    expression,
    returnByValue,
    awaitPromise,
  });
  if (response.exceptionDetails) {
    throw new Error(response.exceptionDetails.exception?.description ?? "Browser evaluation failed");
  }
  return response.result?.value;
}

async function capture(cdp, filename) {
  const response = await cdp.send("Page.captureScreenshot", {
    format: "png",
    captureBeyondViewport: false,
    fromSurface: true,
  });
  await writeFile(path.join(OUTPUT_DIR, filename), Buffer.from(response.data, "base64"));
}

function wait(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}
