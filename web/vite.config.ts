import { defineConfig, loadEnv } from 'vite';
import preact from '@preact/preset-vite';

// Ports and the ngrok domain come from the repo-root .env (STACK-LOCAL §6, §8). Never 5000/7000 or a framework default.
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, '..', ''), ...process.env };
  const apiPort = env.SBA_PORT_API || '8731';
  const webPort = Number(env.SBA_PORT_WEB || '8732');
  const api = `http://127.0.0.1:${apiPort}`;
  const proxy = { '/v1': api, '/packs': api, '/voice': api };
  const allowedHosts = ['localhost', '127.0.0.1', '.ngrok-free.app', '.ngrok.app', '.ngrok-free.dev', '.ngrok.dev'];
  if (env.SBA_NGROK_DOMAIN) allowedHosts.push(env.SBA_NGROK_DOMAIN);
  return {
    plugins: [preact()],
    server: { port: webPort, strictPort: true, host: true, proxy, allowedHosts },
    preview: { port: webPort, strictPort: true, host: true, proxy, allowedHosts },
    test: { environment: 'node', include: ['src/**/*.test.ts'] },
  };
});
