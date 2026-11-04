// Real Vue controls with deployment addresses and synthetic credentials; no provider calls.
import { readFileSync, writeFileSync, unlinkSync } from 'node:fs';
const template = readFileSync(new URL('./verify_model_provider_directory_20261016.mjs', import.meta.url), 'utf8');
const destinations = JSON.parse(readFileSync(new URL('../.env', import.meta.url), 'utf8').split(/\r?\n/).find(line => line.startsWith('MODEL_ACCESS_DESTINATIONS=')).split('=').slice(1).join('='));
let source = template.slice(0, template.indexOf('  for(const width of'));
source = source.replace("const temporary = new URL('./.model-directory-check.mjs'", "const temporary = new URL('./.model-address-check.mjs'")
  .replace('logs/model-provider-directory-20261016/browser', 'logs/model-addresses-20261102/browser')
  .replace(/destinations:\[\{destination_id:'synthetic-destination'[^\n]+/, 'destinations:' + JSON.stringify(destinations) + ',');
source += String.raw`
  await page.getByRole('button',{name:'添加模型服务',exact:true}).click();
  for (const item of directory.filter(item => !['ollama','custom'].includes(item.provider_key))) {
    await page.getByRole('combobox',{name:'供应商',exact:true}).click();
    await page.getByRole('option',{name:item.display_name,exact:true}).click();
    const editAddress=page.getByRole('button',{name:'修改连接名称与地址',exact:true});
    if (await editAddress.count()) await editAddress.click();
    const address=await page.getByLabel('服务地址',{exact:true}).inputValue();
    assert(address.startsWith('https://'), item.provider_key+' missing approved address');
    assert.equal(await page.getByLabel('API Key',{exact:true}).inputValue(),'');
    await page.getByLabel('API Key',{exact:true}).fill('synthetic-unsaved-key');
    observations.push({provider:item.provider_key,address});
  }
  assert.equal(writes.length,0); assert.deepEqual(errors,[]);
  await page.screenshot({path:path.join(output,'addresses.png')});
  writeFileSync(path.join(output,'observations.json'),JSON.stringify({observations,errors,writes},null,2));
  console.log(JSON.stringify(observations));
} finally { await browser?.close(); await server.close(); }
` + '`);\ntry { await import(temporary.href); } finally { unlinkSync(temporary); }\n';
const runner = new URL('./.model-address-runner.mjs', import.meta.url);
writeFileSync(runner, source);
try { await import(runner.href); } finally { unlinkSync(runner); }
