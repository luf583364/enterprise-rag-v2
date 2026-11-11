import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../apps/web/', import.meta.url));
process.env.VITE_DEV_API_PROXY_TARGET = 'http://127.0.0.1:5101';
process.env.VITE_DEV_NO_OPEN = '1';
const server = await createServer({ root, cacheDir: `${root}/node_modules/.vite-association-acceptance`,
  server: { host: '127.0.0.1', port: 5174, strictPort: true, open: false } });
await server.listen();
server.printUrls();
