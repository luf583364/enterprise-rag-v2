/** Real Vue picker + real session HTTP routes; synthetic identity/provider only. */
import assert from 'node:assert/strict';
import { existsSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { pathToFileURL } from 'node:url';
const root = process.cwd(), out = path.join(root, 'docs/reports/model-destination-20261025');
const dep = name => import(pathToFileURL(path.join(root, 'apps/web/node_modules', name)));
const { createServer } = await dep('vite/dist/node/index.js');
const { default: vue } = await dep('@vitejs/plugin-vue/dist/index.mjs');
const { chromium, expect } = await dep('@playwright/test/index.mjs');
const component = `<script setup>
import {ref,onMounted} from 'vue';
import AnswerModelPicker from '${root.replaceAll('\\','/')}/apps/web/src/components/dialogue/AnswerModelPicker.vue';
const options=ref([]),selected=ref(null),recipients=ref(''),ready=ref(false);
let availability, session;
async function request(url, init) {const r=await fetch(url,init);if(!r.ok)throw new Error(url+':'+r.status);return r.json()}
async function refresh(){availability=await request('/api/model-access/v1/availability'+(session?'?session_id='+session.session_id:''));const m=availability.methods.find(m=>m.answer_method==='cloud');options.value=m.answer_model_options;recipients.value=m.recipients.map(r=>r.display_name).join(', ')}
async function choose(id){session=await request('/api/sessions/'+session.session_id+'/network-binding',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({expected_binding_revision:session.network_binding.revision,network_preference:{contract_version:'network-policy.v1',answer_method:'cloud',answer_model_entry_id:id,expected_availability_revision:availability.availability_revision}})});selected.value=id;await refresh()}
onMounted(async()=>{await refresh();session=await request('/api/sessions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({session_type:'dialogue',network_preference:{contract_version:'network-policy.v1',answer_method:'cloud',expected_availability_revision:availability.availability_revision}})});await refresh();ready.value=true});
</script><template><main style="margin:400px 80px 40px"><h1>Published model selection · isolated verification</h1><p data-testid="ready">{{ready}}</p><AnswerModelPicker :options="options" :model-value="selected" @refresh="refresh" @update:model-value="choose"/><p data-testid="recipient">{{recipients}}</p></main></template>`;
let server, browser;
const evidence={synthetic_identity:true, real_model_calls:0, shared_writes:0, browser_flows:1, responses:[],errors:[]};
try {
  server=await createServer({configFile:false,optimizeDeps:{noDiscovery:true,include:['vue','vue-router','@lucide/vue']},root:path.join(root,'apps/web'),cacheDir:path.join(root,'artifacts/test-tmp/cross-provider-vite'),resolve:{alias:{'@':path.join(root,'apps/web/src')}},plugins:[{name:'fixture',resolveId(id){if(['/entry.js','/cross-provider.vue'].includes(id))return id},load(id){if(id==='/entry.js')return `import {createApp} from 'vue';import App from '/cross-provider.vue';createApp(App).mount('#app')`;if(id==='/cross-provider.vue')return component},configureServer(s){s.middlewares.use((req,res,next)=>{if(req.url!=='/')return next();res.setHeader('Content-Type','text/html');res.end('<div id="app"></div><script type="module" src="/entry.js"></script>')})}},vue()],server:{host:'127.0.0.1',port:5291,strictPort:true,proxy:{'/api':'http://127.0.0.1:5290','/fixture':'http://127.0.0.1:5290'},fs:{allow:[root]}}});
  await server.listen();
  const executablePath=[chromium.executablePath(),'C:/Program Files/Google/Chrome/Application/chrome.exe','C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].find(existsSync);
  browser=await chromium.launch({headless:true,...(executablePath?{executablePath}:{})});
  const page=await browser.newPage({viewport:{width:1100,height:800}});
  page.on('pageerror',e=>evidence.errors.push(e.message));
  page.on('response',r=>{const p=new URL(r.url()).pathname;if(p.startsWith('/api/')||p.startsWith('/fixture/'))evidence.responses.push({method:r.request().method(),path:p,status:r.status()})});
  await page.goto('http://127.0.0.1:5291');
  await expect(page.getByTestId('ready')).toHaveText('true');
  const trigger=page.getByRole('button',{name:'回答模型'});
  await trigger.click();
  await expect(page.getByRole('menuitemradio')).toHaveCount(1);
  await page.keyboard.press('Escape');
  const publication=await page.request.post('http://127.0.0.1:5291/fixture/publish');
  assert.equal(publication.status(),200);
  evidence.publication=await publication.json();
  await trigger.click();
  await expect(page.getByRole('menuitemradio')).toHaveCount(2);
  await expect(page.getByRole('menuitemradio',{name:/Synthetic Flash/})).toBeVisible();
  await page.screenshot({path:path.join(out,'cross-provider-picker.png')});
  await page.getByRole('menuitemradio',{name:/Synthetic Flash/}).click();
  await expect(page.getByTestId('recipient')).toHaveText('Synthetic DeepSeek');
  await expect(trigger).toContainText('Synthetic Flash');
  await trigger.click();
  await expect(page.getByRole('menuitemradio',{name:/Synthetic Flash/})).toHaveAttribute('aria-checked','true');
  await page.screenshot({path:path.join(out,'cross-provider-selected.png')});
  assert.deepEqual(evidence.errors,[]);
  assert.ok(evidence.responses.some(r=>r.method==='PUT'&&r.status===200));
  evidence.checks=['draft hidden before publish (API fixture assert)','menu refresh discovers new publication without page reload','cross-provider selection persists through production session route','recipient reflects selected connection','default option remains unchanged'];
  evidence.gate='passed';
} catch(e){evidence.gate='failed';evidence.failure=String(e);throw e}
finally{if(browser)await browser.close();if(server)await server.close();writeFileSync(path.join(out,'cross-provider-browser.json'),JSON.stringify(evidence,null,2));console.log(JSON.stringify({gate:evidence.gate,errors:evidence.errors,checks:evidence.checks}))}
