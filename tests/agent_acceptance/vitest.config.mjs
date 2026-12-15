import {createRequire} from 'node:module';
import {fileURLToPath,pathToFileURL} from 'node:url';
import path from 'node:path';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'../..');
const web=path.join(root,'apps/web');
const ws=path.join(root,'tests/agent_comprehensive_runtime/ws');
const require=createRequire(path.join(web,'package.json'));
const {default:vue}=await import(pathToFileURL(require.resolve('@vitejs/plugin-vue')).href);
const alias={'@vue/server-renderer':require.resolve('@vue/server-renderer'),'thinking-orbs/engine':require.resolve('thinking-orbs/engine'),'@':path.join(ws,'apps/web/src'),
  '@shared':path.join(ws,'packages/shared-types/src')};
for(const name of Object.keys(require('./package.json').dependencies))alias[name]=path.join(web,'node_modules',name);
export default {root:path.join(ws,'apps/web'),plugins:[vue()],resolve:{alias},
  cacheDir:path.join(root,'tests/agent_comprehensive_runtime/vitest-cache'),
  test:{include:['src/api/chat*.test.ts','src/api/business*.test.ts','src/stores/chat*.test.ts','src/stores/dialogue*.test.ts','src/utils/sseParser*.test.ts','src/utils/safeMarkdown.test.ts']}};
