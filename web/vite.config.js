import { defineConfig } from 'vite';

export default defineConfig({
  // Fonts stay as files: the server's CSP allows 'self' only.
  build: {
    outDir: 'dist',
    chunkSizeWarningLimit: 700,
    assetsInlineLimit: 0,
    // Three.js changes less often than the room built with it: its own file, cached apart.
    rollupOptions: { output: { manualChunks: (id) => (id.includes('node_modules/three') ? 'three' : undefined) } },
  },
  server: { proxy: Object.fromEntries(['/demo', '/subjects', '/memories', '/conversations', '/knowledge', '/campaigns', '/erasures', '/reports'].map((p) => [p, 'http://127.0.0.1:8099'])) },
});
