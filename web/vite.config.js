import { defineConfig } from 'vite';

export default defineConfig({
  // Fonts stay as files: the server's CSP allows 'self' only.
  build: { outDir: 'dist', assetsInlineLimit: 0, chunkSizeWarningLimit: 700 },
  server: { proxy: Object.fromEntries(['/demo', '/subjects', '/memories', '/conversations', '/knowledge', '/campaigns', '/erasures', '/reports'].map((p) => [p, 'http://127.0.0.1:8099'])) },
});
