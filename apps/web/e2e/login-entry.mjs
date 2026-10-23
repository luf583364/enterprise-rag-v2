// Real login form, router and stores against browser-only fixtures; no live API traffic.
import assert from 'node:assert/strict';
import { existsSync, mkdirSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { chromium, expect } from '@playwright/test';
import { createServer } from 'vite';
import { fixtureFor } from '../../../scripts/fixtures/theme-suite-api.mjs';

const root = fileURLToPath(new URL('../', import.meta.url));
const output = path.join(root, '.audit/composer-layout-20261022/browser');
mkdirSync(output, { recursive: true });
const server = await createServer({ root, mode: 'test', cacheDir: path.join(output, 'vite-cache'),
  server: { host: '127.0.0.1', port: 5196, strictPort: true, open: false } });
let browser;
const checks = [];
try {
  await server.listen();
  const origin = 'http://127.0.0.1:' + server.httpServer.address().port;
  browser = await chromium.launch({ headless: true, ...(existsSync('C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe')
    ? { executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' } : {}) });

  async function scenario(name, options, run) {
    const context = await browser.newContext({ viewport: { width: 1680, height: 1050 }, reducedMotion: options.reducedMotion ?? 'reduce' });
    const page = await context.newPage();
    const errors = [], unexpected = [], requests = [];
    let signedIn = Boolean(options.restored);
    const user = { user_id: 'entry-preview', username: 'preview-user', display_name: options.displayName || '界面验收账号',
      status: 'ACTIVE', role: 'viewer', department: '界面验收', must_change_password: Boolean(options.passwordChange) };
    const sessions = options.empty ? [] : [{ session_id: 'history-dialogue', session_type: 'dialogue',
      title: '历史对话（测试示例）', message_revision: 1, created_at: '2026-10-21T00:00:00Z', updated_at: '2026-10-21T00:00:00Z' }];
    if (options.historyMany) sessions.push(...[
      ['history-knowledge', '知识检索（测试示例）', '2026-10-22T00:20:00Z'],
      ['history-analysis', '业务分析（测试示例）', '2026-10-22T00:10:00Z'],
      ['history-file', '资料阅读（测试示例）', '2026-10-15T00:00:00Z'],
    ].map(([session_id, title, at]) => ({ session_id, title, session_type: 'dialogue', message_revision: 1, created_at: at, updated_at: at })));
    await context.addInitScript(restored => {
      if (!localStorage.getItem('dhe.color-theme')) localStorage.setItem('dhe.color-theme', 'apricot');
      if (restored) localStorage.setItem('enterprise-rag-v2:session-present', '1');
    }, options.restored);
    page.on('pageerror', error => errors.push(error.message));
    await page.route('**/*', async route => {
      const url = new URL(route.request().url()), method = route.request().method(), endpoint = url.pathname;
      if (url.origin !== origin) { unexpected.push(url.href); return route.abort(); }
      if (!endpoint.startsWith('/api/')) return route.continue();
      requests.push(method + ' ' + endpoint);
      let data, status = 200;
      if (endpoint === '/api/auth/login' && method === 'POST') {
        assert.deepEqual(route.request().postDataJSON(), { username: 'preview-user', password: 'fixture-only-password' });
        signedIn = !options.rejected;
        status = signedIn ? 200 : 401;
        data = signedIn ? { user } : { detail: 'Invalid credentials' };
      } else if (endpoint === '/api/auth/me') { data = signedIn ? user : { detail: 'Unauthorized' }; status = signedIn ? 200 : 401; }
      else if (endpoint === '/api/auth/me/access-context') data = { user_id: user.user_id, status: 'ACTIVE', roles: [],
        capabilities: options.capabilities ?? [], authorization_revision: 1 };
      else if (endpoint === '/api/sessions' && method === 'GET') {
        if (options.historyDelay) await new Promise(resolve => setTimeout(resolve, options.historyDelay));
        data = sessions;
      } else if (endpoint === '/api/sessions' && method === 'POST') {
        const body = route.request().postDataJSON();
        assert.equal(body.session_type, 'dialogue');
        assert.ok(body.session_id || body.network_preference);
        data = { ...body, session_id: body.session_id ?? `fixture-new-${sessions.length}`, message_revision: 0,
          created_at: '2026-10-22T00:00:00Z', updated_at: '2026-10-22T00:00:00Z' };
        if (body.network_preference) data.network_binding = { session_id: data.session_id, actor_id: user.user_id,
          workspace_id: 'test-only', data_profile_version: 'fixture-only', answer_method: body.network_preference.answer_method,
          answer_model_entry_id: 'fixture-model', recipient_set_hash: 'fixture-only', revision: 1, created_at: data.created_at };
        sessions.unshift(data);
      } else if (/^\/api\/sessions\/[^/]+\/messages$/.test(endpoint)) {
        const id = endpoint.split('/')[3];
        data = !id.startsWith('history-') ? [] : [{ message_id: 'history-message-' + id, session_id: id, role: 'user',
          content: '这条历史消息仍然保留（测试示例）', citations: [], request_id: null, ordinal: 1, session_revision: 1,
          idempotent_replay: false, delivery_status: 'complete', error_code: null, created_at: '2026-10-21T00:00:00Z' }];
      } else if (options.composerCheck && endpoint.endsWith('/memory-capability')) data = {
        session_id: endpoint.split('/')[3], enabled: true, mode: 'primary', session_revision: 0,
        turn_state: 'ready', client_history_required: false, client_message_writes_allowed: false, expected_revision_required: true,
      };
      else if (options.composerCheck && endpoint.endsWith('/title-suggestion')) data = { title: '' };
      else if (options.composerCheck && endpoint === '/api/chat' && method === 'POST') {
        await new Promise(resolve => setTimeout(resolve, 500));
        data = { request_id: 'composer-preview', answer: '这是一条浏览器测试回复，用于检查输入框的位置与交互。', citations: [] };
      }
      else if (endpoint.endsWith('/pending-task')) data = { schema_version: 'pending-task-view.v1', status: 'none', task: null };
      else if (/^\/api\/sessions\/[^/]+\/network-binding$/.test(endpoint) && method === 'PUT') {
        const session = sessions.find(item => item.session_id === endpoint.split('/')[3]);
        const preference = route.request().postDataJSON().network_preference;
        assert.equal(preference.answer_method, 'intranet');
        session.network_binding = { session_id: session.session_id, actor_id: user.user_id, workspace_id: 'test-only',
          data_profile_version: 'fixture-only', answer_method: 'intranet', answer_model_entry_id: 'fixture-model',
          recipient_set_hash: 'fixture-only', revision: 1, created_at: '2026-10-22T00:00:00Z' };
        data = session;
      }
      else if (endpoint === '/api/model-access/v1/availability') data = { contract_version: 'model-access.v1',
        availability_revision: 'fixture-only', default_answer_method: options.modelReady ? 'intranet' : null,
        methods: ['intranet', 'cloud', 'web_search'].map(answer_method => ({ answer_method, available: Boolean(options.modelReady && answer_method === 'intranet'),
          answer_model_options: options.modelReady && answer_method === 'intranet' ? [{ model_entry_id: 'fixture-model',
            display_name: '界面验收模型', model_id: 'fixture-only', is_default: true, provider_key: 'custom' }] : [],
          reason_code: options.modelReady && answer_method === 'intranet' ? null : 'purpose_model_unavailable', model_summary: [], recipients: [] })) };
      else if (['/api/reports/tasks', '/api/report-notifications', '/api/chat/attachments'].includes(endpoint)) data = [];
      else if (endpoint === '/api/chat/skills') data = { contractVersion: 'chat-skill-shortcuts.v1', entries: [] };
      else data = fixtureFor(endpoint + url.search, method);
      if (endpoint === '/api/model-access/v1/availability') {
        if (options.availabilityDelay) await new Promise(resolve => setTimeout(resolve, options.availabilityDelay));
        if (options.networkFailure) { status = 503; data = { detail: { code: 'network_policy_unavailable' } }; }
      }
      if (data === undefined) { unexpected.push(method + ' ' + endpoint); status = 503; data = { detail: 'Unavailable test fixture' }; }
      return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(data) });
    });
    try {
      await run(page, sessions, requests);
      assert.deepEqual(errors, []);
      assert.deepEqual(unexpected, []);
      assert.ok(!requests.some(request => /^(DELETE|PATCH) /.test(request)), 'Login must not edit or delete history');
      assert.ok(!requests.some(request => request.startsWith('PUT ') && !request.endsWith('/network-binding')));
      checks.push(name);
      console.log('PASS ' + name);
    } catch (error) {
      writeFileSync(path.join(output, 'failure.json'), JSON.stringify({ name, errors, unexpected, requests,
        state: await page.evaluate(async () => {
          const { useSessionsStore } = await import('/src/stores/sessions.ts');
          const { useDialogueStore } = await import('/src/stores/dialogue.ts');
          return { active: useSessionsStore().activeDialogueSessionId, session: useDialogueStore().sessionId,
            messages: useDialogueStore().messages, historyError: useDialogueStore().historyLoadError };
        }),
      }, null, 2));
      await page.screenshot({ path: path.join(output, 'failure.png'), fullPage: true });
      throw error;
    } finally { await context.close(); }
  }

  async function login(page, target = '/login') {
    await page.goto(origin + target);
    await page.getByPlaceholder('请输入账号').fill('preview-user');
    await page.getByPlaceholder('请输入密码').fill('fixture-only-password');
    await page.locator('button.submit').click();
  }
  async function welcome(page) {
    await expect(page).toHaveURL(origin + '/dialogue');
    await expect(page.getByRole('heading', { level: 1 })).toBeVisible();
    await expect(page.locator('.dialogue-main.is-welcome')).toBeVisible();
    await expect(page.getByRole('link', { name: '智能对话', exact: true }).locator('svg')).toHaveClass(/lucide-message-circle-more/);
  }
  for (const reducedMotion of ['no-preference', 'reduce']) {
    await scenario('Composer grows, shrinks and docks after sending: ' + reducedMotion, {
      composerCheck: true, reducedMotion, modelReady: true, capabilities: ['knowledge.query.execute'],
    }, async (page, _sessions, requests) => {
      await login(page); await welcome(page);
      const input = page.getByRole('combobox', { name: '输入对话问题' });
      await expect(page.getByRole('button', { name: '查企业知识', exact: true })).toBeEnabled();
      await page.evaluate(() => {
        document.documentElement.dataset.colorTheme = 'pine';
        window.composerMotions = [];
        window.originalEditor = document.querySelector('.composer-input');
        const animate = Element.prototype.animate;
        Element.prototype.animate = function (frames, options) {
          const motion = animate.call(this, frames, options);
          if (this.matches('.composer-card')) {
            const record = { frames, positions: [], finished: false };
            window.composerMotions.push(record);
            const sample = () => {
              record.positions.push(this.getBoundingClientRect().top);
              if (motion.playState === 'running') requestAnimationFrame(sample);
            };
            sample();
            motion.finished.then(() => { record.finished = true; }, () => {});
          }
          return motion;
        };
      });
      const height = () => input.evaluate(el => el.clientHeight);
      await page.waitForTimeout(220);
      const emptyHeight = await height();
      assert.ok(emptyHeight <= 44, 'Empty editor should be compact');
      assert.ok((await page.locator('.composer-card').boundingBox()).width <= 801);
      if (reducedMotion === 'no-preference') await page.screenshot({ path: path.join(output, 'composer-empty.png') });
      await input.fill('请帮我整理这份资料');
      assert.equal(await height(), emptyHeight, 'One line keeps the compact height');
      await input.press('Shift+Enter');
      await expect(input).toHaveValue('请帮我整理这份资料\n');
      await input.dispatchEvent('keydown', { key: 'Enter', code: 'Enter', isComposing: true, bubbles: true });
      assert.ok(!requests.includes('POST /api/chat'), 'IME confirmation must not send');
      const draft = Array.from({ length: 6 }, (_, i) => `${i + 1}. 请整理资料中的关键事实，注明来源与待确认事项。`).join('\n');
      await input.fill(draft);
      await expect.poll(height).toBeGreaterThan(emptyHeight + 70);
      if (reducedMotion === 'no-preference') await page.screenshot({ path: path.join(output, 'composer-expanded.png') });
      await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
      await page.evaluate(text => navigator.clipboard.writeText(text), draft.repeat(8));
      await input.press('ControlOrMeta+A'); await input.press('ControlOrMeta+V');
      await expect(input).toHaveValue(draft.repeat(8));
      await expect.poll(height).toBeLessThanOrEqual(240);
      const overflow = await input.evaluate(el => ({ scroll: el.scrollHeight, client: el.clientHeight }));
      assert.ok(overflow.scroll > overflow.client, 'Long drafts scroll inside the bounded editor');
      await input.fill(''); await expect.poll(height).toBe(emptyHeight);
      const wrapped = '请整理关键事实并标注来源，'.repeat(15);
      await input.fill(wrapped);
      const wideHeight = await height();
      await page.setViewportSize({ width: 1100, height: 720 });
      await expect.poll(height).toBeGreaterThan(wideHeight);
      assert.ok(await height() <= 216, 'Short desktop viewport leaves room for messages and controls');
      if (reducedMotion === 'no-preference') await page.screenshot({ path: path.join(output, 'composer-desktop-1100.png') });
      await page.setViewportSize({ width: 1680, height: 1050 });
      await expect.poll(height).toBe(wideHeight);
      await input.fill('请帮我整理这份资料');
      await input.press('Enter');
      await expect(page.locator('.dialogue-main.is-welcome')).toHaveCount(0);
      await expect(page.getByText('这是一条浏览器测试回复，用于检查输入框的位置与交互。', { exact: true })).toBeVisible();
      await expect(input).toHaveValue('');
      await expect(input).toBeFocused();
      await expect.poll(height).toBe(emptyHeight);
      const dock = await page.locator('.composer-card').evaluate(el => ({
        bottom: el.getBoundingClientRect().bottom, viewport: innerHeight,
        sameEditor: document.querySelector('.composer-input') === window.originalEditor,
      }));
      assert.ok(dock.viewport - dock.bottom <= 40 && dock.viewport >= dock.bottom, JSON.stringify(dock));
      assert.ok(dock.sameEditor, 'Docking preserves the same textarea');
      const motions = await page.evaluate(() => window.composerMotions);
      assert.equal(motions.length, reducedMotion === 'reduce' ? 0 : 1);
      if (motions.length) {
        assert.ok(motions[0].finished);
        assert.ok(motions[0].positions.at(-1) > motions[0].positions[0] + 80, JSON.stringify(motions));
        writeFileSync(path.join(output, 'composer-motion.json'), JSON.stringify({ emptyHeight, wideHeight, overflow, dock, motions }, null, 2));
      }
      if (reducedMotion === 'no-preference') await page.screenshot({ path: path.join(output, 'composer-docked.png') });
      await input.fill(draft);
      await expect.poll(height).toBeGreaterThan(emptyHeight + 70);
      assert.ok(Math.abs((await page.locator('.composer-card').boundingBox()).y + (await page.locator('.composer-card').boundingBox()).height - dock.bottom) < 2, 'Docked editor grows upwards');
      await input.fill('继续整理'); await input.press('Enter');
      await expect.poll(() => requests.filter(request => request === 'POST /api/chat').length).toBe(2);
      await expect(page.getByRole('button', { name: '停止回答', exact: true })).toHaveCount(0);
      assert.equal(await page.evaluate(() => window.composerMotions.length), motions.length, 'Later turns must not replay the welcome transition');
      await page.getByTitle('新建业务对话', { exact: true }).click();
      await welcome(page); await expect.poll(height).toBe(emptyHeight);
      await page.locator('.session-main').filter({ hasText: '历史对话（测试示例）' }).click();
      await expect(page.locator('.dialogue-main.is-welcome')).toHaveCount(0);
      assert.equal(await page.evaluate(() => window.composerMotions.length), motions.length, 'History navigation must not animate as a new send');
    });
  }
  await scenario('Default login opens welcome, keeps history selectable and workbench reachable', {
    historyDelay: 180, historyMany: true, modelReady: true, capabilities: ['system.platform.manage', 'knowledge.kb.read', 'knowledge.query.execute', 'business.analytics.execute'],
  }, async (page, sessions, requests) => {
    await login(page); await welcome(page);
    await expect(page.getByRole('button', { name: '查企业知识', exact: true })).toBeEnabled();
    assert.equal(sessions.length, 5);
    await expect(page.locator('.welcome-resume')).toHaveCount(0);
    await expect(page.locator('.session-group-title', { hasText: '今天' })).toBeVisible();
    await expect(page.locator('.session-group-title', { hasText: '更早' })).toBeVisible();
    await expect(page.getByRole('heading', { name: '开始新的对话', exact: true })).toBeVisible();
    for (const width of [1920, 1440, 1280]) {
      await page.setViewportSize({ width, height: 1000 });
      await page.screenshot({ path: path.join(output, 'dialogue-welcome-' + width + '.png'), fullPage: true });
      const geometry = await page.locator('.composer-card').evaluate(el => {
        const box = el.getBoundingClientRect(); return { left: box.left, right: box.right, viewport: innerWidth, scroll: document.documentElement.scrollWidth };
      });
      assert.ok(geometry.left >= 0 && geometry.right <= width && geometry.scroll <= width, JSON.stringify(geometry));
      const alignment = await page.locator('.dialogue-main').evaluate(el => {
        const title = el.querySelector('h1').getBoundingClientRect();
        const composer = el.querySelector('.composer-card').getBoundingClientRect();
        const buttons = [...el.querySelectorAll('.welcome-starters button')].map(button => button.getBoundingClientRect());
        return { title: (title.left + title.right) / 2, composer: (composer.left + composer.right) / 2,
          starters: (buttons[0].left + buttons.at(-1).right) / 2, titleBottom: title.bottom, composerTop: composer.top };
      });
      assert.ok(Math.abs(alignment.title - alignment.composer) < 2 && Math.abs(alignment.starters - alignment.composer) < 2, JSON.stringify(alignment));
      assert.ok(alignment.titleBottom < alignment.composerTop, JSON.stringify(alignment));
      assert.equal(await page.locator('.empty-card').evaluate(el => getComputedStyle(el).animationName), 'none');
    }
    await page.setViewportSize({ width: 1680, height: 941 });
    const palettes = await page.evaluate(async () => (await import('/src/composables/useColorTheme.ts')).COLOR_THEMES);
    const canvases = [];
    for (const theme of palettes) {
      await page.locator('.theme-picker__trigger').click();
      await page.getByRole('button', { name: theme.name + '，', exact: false }).click();
      await expect(page.locator('html')).toHaveAttribute('data-color-theme', theme.id);
      await expect(page.locator('.theme-picker__trigger')).toBeFocused();
      await expect(page.locator('.dialogue-main')).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)');
      canvases.push(await page.locator('.main-panel').evaluate(el => getComputedStyle(el).backgroundImage));
      await page.waitForTimeout(200);
      await page.screenshot({ path: path.join(output, 'welcome-theme-' + theme.id + '.png'), fullPage: true });
    }
    assert.equal(new Set(canvases).size, palettes.length, 'Every palette must reach the system canvas');
    await page.getByRole('link', { name: '智能对话', exact: true }).screenshot({ path: path.join(output, 'dialogue-icon-navigation.png') });
    const writesBefore = requests.filter(request => /^(POST|PUT) /.test(request)).length;
    const starter = page.getByRole('button', { name: '查企业知识', exact: true });
    await starter.focus();
    await expect(page.locator('.welcome-note')).toContainText('制度、流程或产品问题');
    await starter.press('Enter');
    const input = page.getByRole('combobox', { name: '输入对话问题' });
    await expect(input).toBeFocused();
    await expect(input).toHaveValue('请查找关于【主题】的企业知识，概括要点并注明来源。');
    await expect(page.getByRole('button', { name: '分析业务', exact: true })).toBeDisabled();
    assert.equal(requests.filter(request => /^(POST|PUT) /.test(request)).length, writesBefore, 'Starter fills the draft without executing a request');
    await page.screenshot({ path: path.join(output, 'starter-filled.png'), fullPage: true });
    await input.fill('');
    await page.emulateMedia({ reducedMotion: 'no-preference' });
    await page.reload(); await welcome(page);
    assert.match(await page.locator('.empty-card').evaluate(el => getComputedStyle(el).animationName), /^welcome-arrive(?:-|$)/);
    await page.locator('.session-main').filter({ hasText: '知识检索（测试示例）' }).click();
    await expect(page.getByText('这条历史消息仍然保留（测试示例）', { exact: true })).toBeVisible();
    await expect(page.locator('.dialogue-main.is-welcome')).toHaveCount(0);
    await page.reload();
    await welcome(page);
    assert.equal(requests.filter(request => request === 'POST /api/sessions').length, 1, 'Refreshing must not create another conversation');
    await page.getByRole('link', { name: '工作台', exact: true }).click();
    await expect(page).toHaveURL(origin + '/');
  });
  await scenario('Anonymous root opens dialogue after login; new accounts get one empty conversation', { empty: true }, async (page, sessions) => {
    await login(page, '/'); await welcome(page); assert.equal(sessions.length, 1);
    await expect(page.locator('.welcome-resume')).toHaveCount(0);
    await expect(page.getByRole('button', { name: '查企业知识', exact: true })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '分析业务', exact: true })).toHaveCount(0);
    await expect(page.getByRole('button', { name: '阅读文件', exact: true })).toBeDisabled();
    await expect(page.locator('.welcome-note')).toContainText('回答方式与模型');
    await page.screenshot({ path: path.join(output, 'welcome-unavailable.png'), fullPage: true });
  });
  await scenario('Explicit internal deep links return to the requested page', {}, async page => {
    await login(page, '/knowledge'); await expect(page).toHaveURL(origin + '/knowledge');
    await expect(page.locator('.knowledge-page')).toBeVisible();
  });
  await scenario('Unsafe redirect cannot leave the application', {}, async page => {
    await login(page, '/login?redirect=//example.invalid'); await welcome(page);
  });
  await scenario('Restored authenticated login entry also opens welcome', { restored: true }, async page => {
    await page.goto(origin + '/login'); await welcome(page);
  });
  await scenario('Forced password change precedes welcome and does not create a conversation', { passwordChange: true }, async (page, _sessions, requests) => {
    await login(page); await expect(page).toHaveURL(origin + '/change-password');
    await expect(page.getByRole('button', { name: '保存并重新登录' })).toBeVisible();
    assert.ok(!requests.includes('POST /api/sessions'));
  });
  await scenario('Deep-link return cannot bypass console capabilities', {}, async page => {
    await login(page, '/admin/users'); await expect(page).toHaveURL(origin + '/');
    await expect(page.locator('.home-dashboard')).toBeVisible();
  });
  await scenario('Rejected account login stays on the login form', { rejected: true }, async (page, _sessions, requests) => {
    await login(page); await expect(page.locator('.auth-card .error')).toBeVisible();
    await expect(page).toHaveURL(origin + '/login'); assert.ok(!requests.includes('GET /api/sessions'));
  });
  await scenario('Knowledge-only accounts receive relevant starters and preserve their draft', {
    modelReady: true, capabilities: ['knowledge.query.execute'], displayName: '用于检查长姓名与企业部门显示边界的界面验收账号',
  }, async page => {
    await login(page); await welcome(page);
    await expect(page.getByRole('button', { name: '查企业知识', exact: true })).toBeEnabled();
    await expect(page.getByRole('button', { name: '分析业务', exact: true })).toHaveCount(0);
    const input = page.getByRole('combobox', { name: '输入对话问题' });
    await input.fill('保留这段尚未发送的内容');
    await expect(page.getByRole('button', { name: '阅读文件', exact: true })).toBeDisabled();
    await expect(input).toHaveValue('保留这段尚未发送的内容');
  });
  await scenario('Availability loading and failure are explicit, with disabled starters', {
    networkFailure: true, availabilityDelay: 1200, capabilities: ['knowledge.query.execute', 'business.analytics.execute'],
  }, async page => {
    await login(page); await welcome(page);
    await expect(page.locator('.welcome-note')).toContainText('正在确认');
    await expect(page.getByRole('button', { name: '查企业知识', exact: true })).toBeDisabled();
    await page.screenshot({ path: path.join(output, 'welcome-loading.png'), fullPage: true });
    await expect(page.locator('.welcome-note')).toContainText('回答方式暂时无法确认');
    await page.screenshot({ path: path.join(output, 'welcome-error.png'), fullPage: true });
  });
  await scenario('Palette choices preserve drafts, persist and remain keyboard accessible', {
    modelReady: true, capabilities: ['knowledge.query.execute'],
  }, async (page, _sessions, requests) => {
    await page.goto(origin + '/login');
    const palettes = await page.evaluate(async () => (await import('/src/composables/useColorTheme.ts')).COLOR_THEMES);
    await page.getByPlaceholder('请输入账号').fill('preview-user');
    await page.getByPlaceholder('请输入密码').fill('fixture-only-password');
    const trigger = page.locator('.theme-picker__trigger');
    for (const theme of palettes) {
      await trigger.click();
      await page.getByRole('button', { name: theme.name + '，', exact: false }).click();
      await expect(page.locator('html')).toHaveAttribute('data-color-theme', theme.id);
      await expect(page.getByPlaceholder('请输入账号')).toHaveValue('preview-user');
      await expect(page.getByPlaceholder('请输入密码')).toHaveValue('fixture-only-password');
    }
    await page.reload();
    await expect(page.locator('html')).toHaveAttribute('data-color-theme', palettes.at(-1).id);
    await page.screenshot({ path: path.join(output, 'login-butter.png'), fullPage: true });
    await login(page); await welcome(page);
    await expect(page.getByRole('button', { name: '查企业知识', exact: true })).toBeEnabled();
    const input = page.getByRole('combobox', { name: '输入对话问题' });
    await input.fill('切换配色时保留这段草稿');
    const writesBefore = requests.filter(request => /^(POST|PUT) /.test(request)).length;
    const statuses = await page.evaluate(() => ['--c-success', '--c-warning', '--c-danger'].map(token => getComputedStyle(document.documentElement).getPropertyValue(token)));
    for (const theme of palettes) {
      await trigger.click();
      await page.getByRole('button', { name: theme.name + '，', exact: false }).click();
      await expect(input).toHaveValue('切换配色时保留这段草稿');
      assert.deepEqual(await page.evaluate(() => ['--c-success', '--c-warning', '--c-danger'].map(token => getComputedStyle(document.documentElement).getPropertyValue(token))), statuses);
    }
    assert.equal(requests.filter(request => /^(POST|PUT) /.test(request)).length, writesBefore, 'Color changes must not write to any API');
    await input.fill('');
    await page.setViewportSize({ width: 1280, height: 720 });
    await trigger.focus(); await trigger.press('ArrowDown');
    await expect(page.locator('.theme-picker__option')).toHaveCount(palettes.length);
    await expect(page.getByRole('searchbox', { name: '搜索配色' })).toBeFocused();
    await page.getByRole('button', { name: '灵感配色', exact: true }).click();
    await expect(page.locator('.theme-picker__option')).toHaveCount(7);
    await page.getByRole('searchbox', { name: '搜索配色' }).fill('  #3FA796 ');
    await expect(page.locator('.theme-picker__option')).toHaveCount(1);
    await page.getByRole('searchbox', { name: '搜索配色' }).fill('没有这个配色');
    await expect(page.locator('.theme-picker__empty')).toBeVisible();
    await page.getByRole('searchbox', { name: '搜索配色' }).fill('');
    await page.getByRole('button', { name: '经典配色', exact: true }).click();
    await expect(page.locator('.theme-picker__option')).toHaveCount(4);
    await page.getByRole('button', { name: '全部', exact: true }).click();
    await page.locator('.theme-picker__option').first().focus();
    await page.keyboard.press('Home');
    await expect(page.locator('.theme-picker__option').first()).toBeFocused();
    await page.keyboard.press('End');
    await expect(page.locator('.theme-picker__option').last()).toBeFocused();
    await expect(page.locator('.theme-picker__option').last()).toBeInViewport();
    const bounds = await page.getByRole('dialog', { name: '选择配色' }).boundingBox();
    assert.ok(bounds.y >= 0 && bounds.y + bounds.height <= 720, JSON.stringify(bounds));
    await page.screenshot({ path: path.join(output, 'palette-picker-720.png'), fullPage: true });
    await page.keyboard.press('ArrowLeft'); await page.keyboard.press('Enter');
    await expect(page.locator('html')).toHaveAttribute('data-color-theme', palettes.at(-2).id);
    await expect(trigger).toBeFocused();
    await trigger.click(); await page.keyboard.press('Escape'); await expect(trigger).toBeFocused();
    await trigger.click();
    await page.locator('.theme-picker__option').last().focus(); await page.keyboard.press('Tab');
    await expect(page.getByRole('button', { name: '关闭配色面板' })).toBeFocused();
    await page.keyboard.press('Shift+Tab'); await expect(page.locator('.theme-picker__option').last()).toBeFocused();
    await page.mouse.click(8, 8); await expect(page.getByRole('dialog', { name: '选择配色' })).toHaveCount(0);
    await page.reload(); await welcome(page);
    await expect(page.locator('html')).toHaveAttribute('data-color-theme', palettes.at(-2).id);
    await page.setViewportSize({ width: 1680, height: 1050 });
    await trigger.click();
    await page.getByRole('button', { name: '青瓷月桂，', exact: false }).click();
    await trigger.click();
    await page.screenshot({ path: path.join(output, 'palette-picker.png'), fullPage: true });
  });
  writeFileSync(path.join(output, 'results.json'), JSON.stringify({ passed: true, fixture_only: true, checks }, null, 2));
  console.log(JSON.stringify({ passed: true, output, checks }));
} finally { await browser?.close(); await server.close(); }
