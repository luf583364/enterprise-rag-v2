import { createRequire } from 'node:module';
import { pathToFileURL, fileURLToPath } from 'node:url';
import path from 'node:path';
import fs from 'node:fs';

const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const web=path.join(root,'apps/web');
const workspace=path.join(root,'tests/agent_comprehensive_runtime/ws');
const require=createRequire(path.join(web,'package.json'));
const {createServer}=await import(pathToFileURL(path.join(path.dirname(require.resolve('vite/package.json')),'dist/node/index.js')).href);
const {default:vue}=await import(pathToFileURL(require.resolve('@vitejs/plugin-vue')).href);
const dependencies=JSON.parse(fs.readFileSync(path.join(web,'package.json'),'utf8')).dependencies;
const alias={'thinking-orbs/engine':require.resolve('thinking-orbs/engine'),'@':path.join(workspace,'apps/web/src'),'@shared':path.join(workspace,'packages/shared-types/src')};
for(const name of Object.keys(dependencies)) alias[name]=path.join(web,'node_modules',name);
const server=await createServer({configFile:false,root:path.join(workspace,'apps/web'),
  plugins:[vue()],resolve:{alias},cacheDir:path.join(root,'tests/agent_comprehensive_runtime/vite-cache'),
  server:{host:'127.0.0.1',port:5188,strictPort:true,open:false,
    fs:{allow:[workspace,path.join(root,'node_modules'),path.join(web,'node_modules')]},
    proxy:{'/api':'http://127.0.0.1:5118'}}});
await server.listen();
console.log('Isolated web http://127.0.0.1:5188; API 5118');
