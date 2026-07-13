import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";

const DEBUG_URL = process.env.CHROME_DEBUG_URL ?? "http://127.0.0.1:9223";
const APP_URL = process.env.BATCH4_APP_URL ?? "http://127.0.0.1:5173";
const API_KEY = process.env.BATCH4_API_KEY ?? "batch4-manual";
const OUTPUT_DIR = path.resolve(
  process.cwd(),
  "../../docs/reports/business-workspace/screenshots/batch4",
);

await mkdir(OUTPUT_DIR, { recursive: true });

const targets = await fetch(`${DEBUG_URL}/json/list`).then((response) => response.json());
const target = targets.find((item) => item.type === "page");
if (!target?.webSocketDebuggerUrl) throw new Error("No debuggable Chrome page found");

const cdp = await createCdpClient(target.webSocketDebuggerUrl);
await cdp.send("Page.enable");
await cdp.send("Runtime.enable");
await setViewport(cdp, 1440, 1000, 1);
await navigate(cdp, `${APP_URL}/login`);
await evaluate(
  cdp,
  `sessionStorage.setItem("v2_api_key", ${JSON.stringify(API_KEY)}); location.href = ${JSON.stringify(`${APP_URL}/business`)}`,
);
await waitForSelector(cdp, '[data-testid="analytics-empty"]');
await capture(cdp, "batch4-empty-desktop.png");

await evaluate(
  cdp,
  `Array.from(document.querySelectorAll('[aria-label="推荐问题"] button'))
    .find((button) => button.textContent.includes("本月销售额是多少"))?.click()`,
);
await waitForSelector(cdp, '[data-testid="analytics-result"]', 15000);
const recommendedTriggered = await evaluate(
  cdp,
  'document.querySelector(\'[data-testid="analytics-result"]\')?.innerText.includes("¥33,775.89")',
  true,
);
await submitQuestion(cdp, "本月各区域销售额占比");
await waitForExpression(
  cdp,
  'document.querySelector(\'[data-testid="analytics-result"]\')?.innerText.includes("11726.80")',
  15000,
);
const facts = await evaluate(
  cdp,
  `({
    hasKpi: document.body.innerText.includes("¥33,775.89"),
    hasTable: document.body.innerText.includes("11726.80"),
    hasSource: document.body.innerText.includes("数据来源 1 项受治理查询"),
    hasChartCanvas: Boolean(document.querySelector("canvas"))
  })`,
  true,
);
facts.recommendedTriggered = recommendedTriggered;
await capture(cdp, "batch4-result-desktop.png");
await evaluate(
  cdp,
  'document.querySelector(".analysis-card__charts")?.scrollIntoView({ block: "start" })',
);
await wait(250);
await capture(cdp, "batch4-result-chart.png");
await evaluate(
  cdp,
  'document.querySelector(".analysis-card__meta button")?.click(); document.querySelector(".analysis-card__meta")?.scrollIntoView({ block: "center" })',
);
await waitForExpression(cdp, 'document.body.innerText.includes("导出功能即将支持")');
await capture(cdp, "batch4-result-table-meta.png");

await evaluate(cdp, "window.scrollTo(0, 0)");
await setViewport(cdp, 768, 1024, 1);
await capture(cdp, "batch4-result-tablet.png");
await setViewport(cdp, 390, 844, 2);
await capture(cdp, "batch4-result-mobile.png");

await setViewport(cdp, 1440, 1000, 1);
const uiCases = [];
for (const testCase of [
  { id: "sales_amount", question: "本月销售额是多少？", expected: ["¥33,775.89"] },
  { id: "order_count", question: "本月订单数是多少？", expected: ["订单数", "7"] },
  {
    id: "trend",
    question: "查看最近12个月销售额趋势",
    expected: ["2025-01", "27887.51"],
  },
  { id: "yoy", question: "本月销售额同比如何？", expected: ["8.16%"] },
  { id: "mom", question: "本月销售额环比如何？", expected: ["25.82%"] },
  {
    id: "top_customers",
    question: "销售额 Top 10 客户有哪些？",
    expected: ["C010", "35087.18"],
  },
  {
    id: "regional_share",
    question: "本月各区域销售额占比",
    expected: ["East", "11726.80", "34.72"],
  },
  {
    id: "product_decline",
    question: "环比下降最多的产品",
    expected: ["P300", "-11448.28"],
  },
]) {
  await submitQuestion(cdp, testCase.question);
  const expectedExpression = testCase.expected
    .map((token) => `text.includes(${JSON.stringify(token)})`)
    .join(" && ");
  await waitForExpression(
    cdp,
    `(() => { const text = document.querySelector('[data-testid="analytics-result"]')?.innerText ?? ""; return ${expectedExpression}; })()`,
    15000,
  );
  uiCases.push({ id: testCase.id, question: testCase.question, expected: testCase.expected });
}

await submitQuestion(cdp, "全部销售数量是多少？");
await waitForSelector(cdp, '[data-testid="analytics-error"]', 15000);
await capture(cdp, "batch4-error-desktop.png");

const regressionPages = ["qa", "dialogue", "knowledge"];
const regression = {};
for (const page of regressionPages) {
  await navigate(cdp, `${APP_URL}/${page}`);
  await wait(1200);
  regression[page] = await evaluate(
    cdp,
    `({
      path: location.pathname,
      hasInvalidKey: document.body.innerText.includes("invalid api key"),
      hasErrorBanner: Boolean(document.querySelector('[role="alert"]'))
    })`,
    true,
  );
  await capture(cdp, `batch4-regression-${page}.png`);
}

await writeFile(
  path.join(OUTPUT_DIR, "manual-evidence.json"),
  `${JSON.stringify({ appUrl: APP_URL, facts, uiCases, regression }, null, 2)}\n`,
  "utf8",
);
await cdp.close();
console.log(JSON.stringify({ outputDir: OUTPUT_DIR, facts, uiCases, regression }, null, 2));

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

async function submitQuestion(cdp, question) {
  await evaluate(
    cdp,
    `(() => {
      const input = document.querySelector("#business-message");
      const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
      setter.call(input, ${JSON.stringify(question)});
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.closest("form").requestSubmit();
    })()`,
  );
}

async function waitForSelector(cdp, selector, timeout = 10000) {
  await waitForExpression(
    cdp,
    `Boolean(document.querySelector(${JSON.stringify(selector)}))`,
    timeout,
  );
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
    throw new Error(
      response.exceptionDetails.exception?.description ?? "Browser evaluation failed",
    );
  }
  return response.result?.value;
}

async function capture(cdp, filename) {
  const response = await cdp.send("Page.captureScreenshot", {
    format: "png",
    captureBeyondViewport: true,
    fromSurface: true,
  });
  await writeFile(path.join(OUTPUT_DIR, filename), Buffer.from(response.data, "base64"));
}

function wait(milliseconds) {
  return new Promise((resolve) => setTimeout(resolve, milliseconds));
}
