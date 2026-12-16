import { defineConfig } from 'vite';

// In development the API and stream come from the agent server (python -m trading_agents).
// In production the server serves the built files itself, so the paths are same-origin.
const server = process.env.TRADING_AGENTS_SERVER ?? 'http://127.0.0.1:8000';

export default defineConfig({
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': server,
      '/ws': { target: server.replace(/^http/, 'ws'), ws: true },
    },
  },
  build: { outDir: 'dist', emptyOutDir: true },
});
