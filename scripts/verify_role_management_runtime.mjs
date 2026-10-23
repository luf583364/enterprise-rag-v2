// Real login and read-only role UI checks. No role or membership writes.
import assert from 'node:assert/strict';
import { mkdirSync, writeFileSync } from 'node:fs';
import { chromium } from '../apps/web/node_modules/@playwright/test/index.mjs';

process.loadEnvFile(new URL('../.env', import.meta.url));
assert(process.env.SMOKE_USERNAME && process.env.SMOKE_PASSWORD);
const before = process.argv.includes('--before');
const output = new URL('../logs/role-management-20261022/', import.meta.url);
mkdirSync(output, { recursive: true });
const browser = await chromium.launch({ headless: true, executablePath: 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 1080 } });
  const errors = [], writes = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('request', request => {
    if (/\/api\/admin\/(roles|users)/.test(request.url()) && request.method() !== 'GET') writes.push(request.method() + ' ' + new URL(request.url()).pathname);
  });
  await page.goto('http://127.0.0.1:5173/login?redirect=/admin/roles');
  await page.getByPlaceholder('请输入账号').fill(process.env.SMOKE_USERNAME);
  await page.getByPlaceholder('请输入密码').fill(process.env.SMOKE_PASSWORD);
  await page.locator('form button[type="submit"]').click();
  await page.locator('.role-detail .detail-head').waitFor();
  await page.waitForFunction(() => !document.querySelector('.role-detail')?.textContent?.includes('正在加载角色详情'));
  const data = await page.evaluate(async () => {
    const roles = await (await fetch('/api/admin/roles')).json();
    const catalog = await (await fetch('/api/admin/capabilities')).json();
    return { roles, catalog };
  });
  writeFileSync(new URL('runtime-catalog.json', output), JSON.stringify(data, null, 2));
  if (before) {
    await page.screenshot({ path: new URL('before-1440.png', output).pathname.slice(1), fullPage: true });
  } else {
    const selected = data.roles.items[0];
    const server = await page.evaluate(async id => {
      const [permissions, members] = await Promise.all(['capabilities', 'users'].map(async suffix => {
        const response=await fetch('/api/admin/roles/' + encodeURIComponent(id) + '/' + suffix);
        if (!response.ok) throw new Error('Role read failed: ' + response.status);
        return response.json();
      }));
      return { permissions, members };
    }, selected.id);
    const permissions=server.permissions.capabilities;
    const list=page.locator('.role-capabilities');
    const rows=list.locator('tbody tr');
    assert.equal(await rows.count(), Math.min(6, permissions.length));
    assert.equal(await page.getByRole('tab', {name:/权限能力/}).getAttribute('aria-selected'), 'true');
    assert((await page.getByRole('tab', {name:/权限能力/}).innerText()).includes(String(permissions.length)));
    assert((await page.getByRole('tab', {name:/成员/}).innerText()).includes(String(server.members.total)));
    assert((await page.locator('.effective-members').innerText()).includes(String(server.members.items.filter(member => member.assignment.effective).length)));
    const search=list.getByRole('searchbox');
    if (permissions.length>6) {
      await search.fill(permissions.at(-1).name);
      const matches=permissions.filter(item=>[item.name,item.description,item.key].some(value=>value.toLowerCase().includes(permissions.at(-1).name.toLowerCase())));
      assert.equal(await rows.count(), matches.length);
      assert((await list.innerText()).includes(permissions.at(-1).description));
      await search.fill('');
      await list.getByRole('button', {name:/查看全部/}).click();
      assert.equal(await rows.count(),permissions.length);
      await search.fill(permissions.at(-1).description);
      assert((await list.innerText()).includes(permissions.at(-1).name));
      await search.fill('');
      assert.equal(await rows.count(),permissions.length);
      await list.getByRole('button',{name:'收起',exact:true}).click();
    }
    const module=permissions[0].module;
    const moduleLabel=await page.evaluate(async value => (await import('/src/modules/console/components/authorization/capabilityDisplay.ts')).displayCapabilityModule(value),module);
    const modulePicker=list.getByRole('combobox',{name:'筛选权限模块',exact:true});
    await modulePicker.click();
    await page.getByRole('option',{name:moduleLabel,exact:true}).click();
    assert.equal(await rows.count(),Math.min(6,permissions.filter(item=>item.module===module).length));
    await search.fill('不应存在的权限说明XYZ');
    assert((await list.innerText()).includes('没有匹配的权限能力'));
    await search.fill('');
    await modulePicker.click(); await page.getByRole('option',{name:'全部模块',exact:true}).click();
    await page.evaluate(async ()=> (await import('/src/composables/useColorTheme.ts')).useColorTheme().setColorTheme('butter'));
    const geometry=[];
    for(const width of [1440,1920]) {
      await page.setViewportSize({width,height:1080});
      geometry.push(await page.evaluate(()=>{
        const directory=document.querySelector('.role-list').getBoundingClientRect(), detail=document.querySelector('.role-detail').getBoundingClientRect();
        const rows=[...document.querySelectorAll('.role-row')].map(item=>item.getBoundingClientRect().height);
        return {width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,aligned:Math.abs(directory.top-detail.top)<1,equalHeight:Math.abs(directory.height-detail.height)<1,panelHeight:detail.height,rows,summaryHeight:document.querySelector('.detail-head').getBoundingClientRect().height};
      }));
      const layout=geometry.at(-1);
      assert(!layout.overflow && layout.aligned && layout.equalHeight && Math.max(...layout.rows)-Math.min(...layout.rows)<1,JSON.stringify(layout));
      await page.locator('.role-title h2').hover();
      await page.screenshot({path:new URL(`preview-${width}.png`,output).pathname.slice(1),fullPage:true,animations:'disabled'});
    }
    if(permissions.length>6) {
      await page.setViewportSize({width:1920,height:1200});
      await list.getByRole('button',{name:/查看全部/}).click();
      assert.equal(await rows.count(),permissions.length);
      await page.locator('.role-title h2').hover();
      await page.screenshot({path:new URL('expanded-1920.png',output).pathname.slice(1),fullPage:true,animations:'disabled'});
      await list.getByRole('button',{name:'收起',exact:true}).click();
    }
    await page.getByRole('button',{name:'更多操作',exact:true}).click();
    assert.equal(await page.getByRole('menuitem',{name:/配置权限能力/}).isDisabled(), !selected.actions?.set_capabilities?.allowed);
    await page.keyboard.press('Escape');
    await page.getByRole('tab',{name:/成员/}).click();
    assert.equal(await page.locator('.member-table tbody tr').count(),server.members.items.length);
    if(server.members.items.length) {
      await page.setViewportSize({width:1920,height:1600});
      await page.locator('.role-title h2').hover();
      await page.screenshot({path:new URL('members-1920.png',output).pathname.slice(1),fullPage:true,animations:'disabled'});
    }
    assert(await page.getByRole('button',{name:'分配成员',exact:true}).isVisible());
    const duplicate=data.roles.items.find(role=>role.name===selected.name && role.id!==selected.id);
    if(duplicate) {
      const frame=await page.locator('.role-detail').boundingBox();
      await page.locator('.role-row').filter({hasText:duplicate.key}).click();
      await page.waitForFunction(key=>document.querySelector('.role-meta')?.textContent.includes(key),duplicate.key);
      assert.deepEqual(await page.locator('.role-detail').boundingBox(),frame,'Role switches must retain the same panel frame');
      assert.equal(await page.getByRole('tab',{name:/成员/}).getAttribute('aria-selected'),'true');
    }
    await page.goto('http://127.0.0.1:5173/admin/roles?role_id='+encodeURIComponent(selected.id)+'&tab=overview');
    await page.waitForFunction(()=>document.querySelector('#role-tab-capabilities')?.getAttribute('aria-selected')==='true');
    await page.goto('http://127.0.0.1:5173/admin/roles?role_id='+encodeURIComponent(selected.id)+'&tab=members');
    await page.waitForFunction(()=>document.querySelector('#role-tab-members')?.getAttribute('aria-selected')==='true');
    assert.equal(await page.locator('.mock-banner').count(),0);
    writeFileSync(new URL('checks.json',output),JSON.stringify({permissions:permissions.length,totalMembers:server.members.total,effectiveMembers:server.members.items.filter(member=>member.assignment.effective).length,geometry,errors,writes},null,2));
  }
  assert.deepEqual(errors, []);
  assert.deepEqual(writes, []);
  console.log(JSON.stringify({ before, roles: data.roles.items.length, catalog: data.catalog.length, errors, writes }));
} finally { await browser.close(); }
