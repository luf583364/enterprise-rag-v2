// Real shared browser workflow. Each invocation preserves its own evidence.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {execFileSync} from 'node:child_process';
import {readFileSync, writeFileSync, existsSync, mkdirSync} from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

const root = process.cwd();
const [kind, run] = process.argv.slice(2);
assert.ok(['docx', 'xlsx'].includes(kind));
assert.match(run ?? '', /^[a-z0-9-]+$/);
const out = path.join(root, 'docs/reports/attachment-preauth-20261025', run);
assert.ok(!existsSync(out), 'Never overwrite an earlier run');
mkdirSync(out);
const {chromium, expect} = await import(pathToFileURL(path.join(root, 'apps/web/node_modules/@playwright/test/index.mjs')));
const settings = JSON.parse(execFileSync(path.join(root, 'apps/api/.venv/Scripts/python.exe'), ['-B', '-X', 'utf8', '-c', `
import json,sqlite3
from dotenv import dotenv_values
v=dotenv_values('.env')
ref={'docx':'att_68c8609979c544248257382f01ca8b50','xlsx':'att_bf3ff6b76b9f4b489e498ff35bc39fb0'}['${kind}']
c=sqlite3.connect('file:data/app.db?mode=ro',uri=True)
row=c.execute('select file_name,source_session_id from chat_attachment_catalog where attachment_ref=?',(ref,)).fetchone()
print(json.dumps({'credentials':{'username':v['SMOKE_USERNAME'],'password':v['SMOKE_PASSWORD']},'ref':ref,'filename':row[0],'session':row[1]},ensure_ascii=False))
`], {encoding: 'utf8'}));
const evidence = {started_at: new Date().toISOString(), kind, mocked_responses: 0, chat: [], responses: [], errors: []};
const original = readFileSync(path.join(root, 'data/chat_attachments', settings.ref, `original.${kind}`));
evidence.original_file = {name: settings.filename, bytes: original.length, sha256: createHash('sha256').update(original).digest('hex')};
const persist = () => writeFileSync(path.join(out, 'result.json'), JSON.stringify(evidence, null, 2));
let browser, context, page;
try {
  browser = await chromium.launch({headless: true, executablePath: [chromium.executablePath(), 'C:/Program Files/Google/Chrome/Application/chrome.exe'].find(existsSync)});
  context = await browser.newContext({viewport: {width: 1440, height: 1100}});
  const login = await context.request.post('http://127.0.0.1:5100/api/auth/login', {headers: {Origin: 'http://127.0.0.1:5173'}, data: settings.credentials});
  assert.equal(login.status(), 200);
  await context.addInitScript(() => localStorage.setItem('enterprise-rag-v2:session-present', '1'));
  page = await context.newPage();
  page.on('pageerror', e => evidence.errors.push(String(e)));
  page.on('request', r => {
    if (new URL(r.url()).pathname === '/api/chat' && r.method() === 'POST') evidence.chat.push({payload: r.postDataJSON(), at: new Date().toISOString()});
  });
  page.on('response', r => {
    const url = new URL(r.url());
    if (url.pathname.startsWith('/api/')) evidence.responses.push({method: r.request().method(), path: url.pathname, status: r.status()});
  });
  await page.goto('http://127.0.0.1:5173/dialogue');
  await expect(page.getByLabel('输入对话问题', {exact: true})).toBeVisible({timeout: 30000});
  await expect(page.getByRole('button', {name: '上传图片或文件', exact: true})).toBeEnabled({timeout: 30000});
  const expand = page.getByRole('button', {name: '展开对话历史', exact: true});
  if (await expand.count()) await expand.click();
  // Switch away and back before upload: this is the user's reported interaction.
  await page.getByText(kind === 'docx' ? '智能对话 73' : '智能对话 81', {exact: true}).first().click();
  await expect(page.getByRole('button', {name: '上传图片或文件', exact: true})).toBeEnabled({timeout: 30000});
  await page.getByText(kind === 'docx' ? '智能对话 81' : '智能对话 73', {exact: true}).first().click();
  await expect(page.getByRole('button', {name: '上传图片或文件', exact: true})).toBeEnabled({timeout: 30000});
  const before = await context.request.get(`http://127.0.0.1:5100/api/sessions/${settings.session}/messages`);
  evidence.history_before = await before.json();
  await page.locator('input[type=file]').first().setInputFiles({
    name: settings.filename,
    mimeType: kind === 'xlsx' ? 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' : 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    buffer: original,
  });
  await expect(page.locator('.attachment-card.is-ready')).toHaveCount(1, {timeout: 120000});
  evidence.parsed_at = new Date().toISOString();
  await page.getByLabel('输入对话问题', {exact: true}).fill(`请分析文件（${settings.filename}）。请先给出结论，再按文件概览、核心发现和行动建议清晰排版。`);
  await page.screenshot({path: path.join(out, 'ready.png'), fullPage: true});
  const responsePromise = page.waitForResponse(r => new URL(r.url()).pathname === '/api/chat' && r.request().method() === 'POST', {timeout: 180000});
  await page.getByRole('button', {name: '发送消息', exact: true}).click();
  evidence.chat_status = (await responsePromise).status();
  persist();
  console.log(JSON.stringify({run, kind, phase: 'analysis_started'}));
  await expect(page.getByRole('button', {name: '停止回答', exact: true})).toHaveCount(0, {timeout: 240000});
  assert.equal(evidence.chat.at(-1).payload.session_id, settings.session);
  assert.equal(evidence.chat.at(-1).payload.attachment_refs.length, 1);
  const history = await context.request.get(`http://127.0.0.1:5100/api/sessions/${settings.session}/messages`);
  evidence.history_after = await history.json();
  const summaryParagraphs = (evidence.history_after.at(-1)?.structured_result?.answer_view_model?.blocks ?? [])
    .filter(block => block.kind === 'summary' && block.body && block.body !== '—')
    .map(block => block.body.split('\n')[0]);
  // Transport completion can precede the existing text-reveal animation.
  for (const paragraph of summaryParagraphs) {
    await expect(page.locator('.message-row--assistant').last()).toContainText(paragraph, {timeout: 30000});
  }
  evidence.live_text = await page.locator('body').innerText();
  await page.screenshot({path: path.join(out, 'live.png'), fullPage: true});
  const latestAnswer = page.locator('.message-row--assistant').last();
  evidence.latest_answer_text = await latestAnswer.innerText();
  await latestAnswer.evaluate(el => el.scrollIntoView({block: 'start'}));
  await page.screenshot({path: path.join(out, 'answer-start.png'), fullPage: true});
  await page.reload();
  await expect(page.getByLabel('输入对话问题', {exact: true})).toBeVisible({timeout: 30000});
  await expect(page.getByRole('button', {name: '上传图片或文件', exact: true})).toBeEnabled({timeout: 30000});
  for (const paragraph of summaryParagraphs) {
    await expect(page.locator('.message-row--assistant').last()).toContainText(paragraph, {timeout: 30000});
  }
  evidence.reloaded_text = await page.locator('body').innerText();
  evidence.reloaded_answer_text = await page.locator('.message-row--assistant').last().innerText();
  await page.screenshot({path: path.join(out, 'history.png'), fullPage: true});
  evidence.grant_writes = evidence.responses.filter(r => /grant/.test(r.path) && !['GET', 'HEAD'].includes(r.method));
  assert.equal(evidence.chat_status, 200);
  assert.equal(evidence.grant_writes.length, 0);
  evidence.gate = 'captured_requires_semantic_review';
  console.log(JSON.stringify({run, phase: evidence.gate, tail: evidence.live_text.slice(-1800)}));
} catch (error) {
  evidence.gate = 'failed'; evidence.error = String(error);
  if (page) {
    evidence.live_text = await page.locator('body').innerText().catch(() => '');
    await page.screenshot({path: path.join(out, 'failure.png'), fullPage: true}).catch(() => {});
  }
  console.error(String(error)); process.exitCode = 1;
} finally {
  evidence.finished_at = new Date().toISOString(); persist();
  if (context) await context.request.post('http://127.0.0.1:5100/api/auth/logout', {headers: {Origin: 'http://127.0.0.1:5173'}, data: {}}).catch(() => {});
  if (browser) await browser.close();
}
