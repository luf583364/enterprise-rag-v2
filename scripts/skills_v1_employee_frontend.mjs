import { createServer } from '../apps/web/node_modules/vite/dist/node/index.js';
import { fileURLToPath } from 'node:url';
const root = fileURLToPath(new URL('../apps/web/', import.meta.url));
const apiPort = Number(process.env.SYNTHETIC_API_PORT || 5191);
const frontendPort = Number(process.env.SYNTHETIC_FRONTEND_PORT || 5192);
if (![apiPort, frontendPort].every(p => Number.isInteger(p) && p >= 5191 && p <= 5206)) throw new Error('Synthetic ports must stay within 5191..5206');
process.env.VITE_DEV_API_PROXY_TARGET = `http://127.0.0.1:${apiPort}`;
process.env.VITE_DEV_NO_OPEN = '1';
const server = await createServer({ root, cacheDir: `${root}/node_modules/.vite-fixtures/employee-full-flow-${frontendPort}`,
  server: { host: '127.0.0.1', port: frontendPort, strictPort: true, open: false } });
await server.listen();
server.printUrls();
