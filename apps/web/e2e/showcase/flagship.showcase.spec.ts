import { expect, test, type Page, type TestInfo } from "@playwright/test";

import {
  attachRuntimeAudit,
  captureScene,
  chooseAppSelect,
  loginThroughUi,
  logoutCurrentSession,
  presentScene,
  scaledDwell,
  sceneFor,
} from "./browser-support";
import { RuntimeAudit } from "./runtime-audit";
import { SHOWCASE_SCENES } from "./scenes";

const ANALYTICS_QUESTION = "2019年每月销售额趋势";
const KNOWLEDGE_QUESTION =
  "查询合同号 HT0862603030006，列出成交方式、牌号、数量、销售单价 USD、销售总额 USD、采购单价 USD、采购总额 USD 和交期。";
const KNOWLEDGE_SCOPE = "采购款";

test("@record FDE flagship: governed analytics, report, citation and quality loop", async ({
  page,
}, testInfo) => {
  test.slow();
  const audit = new RuntimeAudit();
  audit.attach(page);
  const requestIds: { analytics: string; knowledge: string } = { analytics: "", knowledge: "" };
  let primaryFailure = false;

  try {
    await page.goto("/login", { waitUntil: "domcontentloaded" });
    await presentScene(page, sceneFor("登录与演示边界", SHOWCASE_SCENES), {
      navigate: false,
      dwell: false,
    });
    await loginThroughUi(page, { navigate: false });
    await presentScene(page, sceneFor("首页任务入口", SHOWCASE_SCENES), { navigate: false });

    const dialogueScene = sceneFor("智能对话主链", SHOWCASE_SCENES);
    await presentScene(page, dialogueScene, { dwell: false });
    await expect(page.getByLabel("本次对话设置")).toBeVisible();

    await chooseAppSelect(page, "查询方式", "经营数据");
    const analyticsResponsePromise = page.waitForResponse(
      (response) =>
        response.url().includes("/api/business/analytics") &&
        response.request().method() === "POST",
      { timeout: 180_000 },
    );
    await submitDialogue(page, ANALYTICS_QUESTION);
    const analyticsResponse = await analyticsResponsePromise;
    expect(analyticsResponse.status()).toBe(200);
    const analyticsPayload = (await analyticsResponse.json()) as { trace_id?: string };
    requestIds.analytics =
      analyticsResponse.headers()["x-request-id"] || analyticsPayload.trace_id || "";
    expect(requestIds.analytics).not.toBe("");

    const analyticsCard = page.getByLabel("描述性分析结果").last();
    await expect(analyticsCard).toBeVisible({ timeout: 180_000 });
    await expect(
      analyticsCard.getByRole("heading", { name: "时间趋势", level: 2 }),
    ).toBeVisible();
    await expect(analyticsCard).toContainText(/2,299,145,758/);
    await expect(analyticsCard).toContainText(/8[,]?241/);
    await expect(analyticsCard).toContainText("数据截止");
    await expect(analyticsCard).toContainText("受治理查询");
    await captureScene(page, testInfo, dialogueScene, "analytics-ready");

    await analyticsCard.getByRole("button", { name: "生成正式报告" }).click();
    const reportCard = analyticsCard.getByLabel("已生成的销售分析报告");
    await expect(reportCard).toBeVisible({ timeout: 120_000 });
    const previewButton = reportCard.getByRole("button", { name: "查看正式报告" });
    await expect(previewButton).toBeVisible();
    await previewButton.click();
    const preview = page.locator('[role="dialog"][aria-labelledby="report-preview-title"]');
    await expect(preview).toBeVisible({ timeout: 120_000 });
    await expect(preview.locator('iframe[title$="预览"]')).toBeVisible();
    await captureScene(page, testInfo, sceneFor("报告导出与交付", SHOWCASE_SCENES), "preview");
    await preview.getByRole("button", { name: "关闭正式报告预览" }).click();

    await page.getByRole("button", { name: "新建业务对话" }).click();
    await chooseAppSelect(page, "查询方式", "企业知识");
    await chooseAppSelect(page, "资源范围模式", "指定业务范围");
    const checklist = page.getByLabel("指定业务范围");
    await expect(checklist).toBeVisible();
    const target = checklist.getByRole("checkbox", { name: KNOWLEDGE_SCOPE });
    await expect(target).toBeVisible();
    if (!(await target.isChecked())) await target.check();
    const checked = checklist.getByRole("checkbox");
    for (let index = 0; index < (await checked.count()); index += 1) {
      const checkbox = checked.nth(index);
      const label = (await checkbox.locator("xpath=..").innerText()).trim();
      if (label !== KNOWLEDGE_SCOPE && (await checkbox.isChecked())) await checkbox.uncheck();
    }

    await submitDialogue(page, KNOWLEDGE_QUESTION);
    const knowledgeAnswer = page.locator("article.message--assistant").last();
    await expect(knowledgeAnswer).toBeVisible({ timeout: 180_000 });
    await expect(knowledgeAnswer).toContainText(/\d+ 条引用/, { timeout: 180_000 });
    await expect(knowledgeAnswer).toContainText("7.22采购款.xlsx");
    await expect(knowledgeAnswer).toContainText("T03");
    await expect(knowledgeAnswer).toContainText("129500");
    await knowledgeAnswer.getByRole("button", { name: /7\.22采购款\.xlsx/ }).click();

    const evidencePanel = page.getByLabel("知识库与检索上下文");
    await expect(evidencePanel.getByRole("heading", { name: "引用来源（1）" })).toBeVisible();
    await expect(evidencePanel).toContainText(/Sheet1:r1\b/);
    const requestValue = evidencePanel
      .getByText("请求ID", { exact: true })
      .locator("..")
      .locator("dd");
    requestIds.knowledge = (await requestValue.innerText()).trim();
    expect(requestIds.knowledge).not.toBe("");
    await captureScene(page, testInfo, dialogueScene, "xlsx-citation-ready");

    await presentTrace(page, requestIds.knowledge, testInfo);
    await presentScene(page, sceneFor("问题闭环", SHOWCASE_SCENES));
    await presentScene(page, sceneFor("检索质量评测", SHOWCASE_SCENES));
    await presentScene(page, sceneFor("Query Catalog 治理目录", SHOWCASE_SCENES));
    await presentScene(page, sceneFor("权限策略", SHOWCASE_SCENES));
    await presentScene(page, sceneFor("报告导出与交付", SHOWCASE_SCENES));

    await testInfo.attach("showcase-request-ids", {
      body: Buffer.from(
        JSON.stringify({ schema: "showcase-request-ids.v1", ...requestIds }, null, 2),
      ),
      contentType: "application/json",
    });
    await page.waitForTimeout(scaledDwell(20_000));
  } catch (error) {
    primaryFailure = true;
    throw error;
  } finally {
    await logoutCurrentSession(page).catch(() => undefined);
    await attachRuntimeAudit(testInfo, audit, { assertClean: !primaryFailure });
  }
});

async function submitDialogue(page: Page, question: string): Promise<void> {
  const composer = page.getByPlaceholder("输入订单号、销售指标或其他业务问题...");
  await composer.fill(question);
  await page.getByRole("button", { name: "发送", exact: true }).click();
  await expect(page.getByRole("button", { name: "处理中", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "发送", exact: true })).toBeVisible({
    timeout: 180_000,
  });
}

async function presentTrace(page: Page, requestId: string, testInfo: TestInfo): Promise<void> {
  const traceScene = sceneFor("请求诊断与五层快照", SHOWCASE_SCENES);
  await page.goto(traceScene.route, { waitUntil: "domcontentloaded" });
  await expect(page.getByRole("navigation", { name: "线上 Trace 三段验收流程" })).toBeVisible();
  const search = page.getByPlaceholder("request_id / route / answer preview");
  await search.fill(requestId);
  await expect(page.getByText(requestId, { exact: false }).first()).toBeVisible({
    timeout: 60_000,
  });
  await page.getByText(requestId, { exact: false }).first().click();
  await expect(page.getByRole("heading", { name: "五层运行快照" })).toBeVisible({
    timeout: 60_000,
  });
  await presentScene(page, traceScene, { navigate: false });
  await captureScene(page, testInfo, traceScene, "five-layer");

  const traceNavigation = page.getByRole("navigation", { name: "线上 Trace 三段验收流程" });
  await traceNavigation.getByRole("button", { name: /执行链路对比/ }).click();
  await expect(page.getByText("Execution + Evidence", { exact: false }).first()).toBeVisible();
  await presentScene(page, sceneFor("执行链路对比", SHOWCASE_SCENES), { navigate: false });

  await traceNavigation.getByRole("button", { name: /答案质量复核/ }).click();
  await expect(page.getByText("Analysis + Delivery", { exact: false }).first()).toBeVisible();
  await presentScene(page, sceneFor("答案质量复核", SHOWCASE_SCENES), { navigate: false });
}
