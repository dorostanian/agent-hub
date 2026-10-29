import { defineConfig } from 'vite';
import { svelte } from '@sveltejs/vite-plugin-svelte';
import tailwindcss from '@tailwindcss/vite';

const hub = process.env.HUB_DEV_URL ?? 'http://127.0.0.1:8790';

export default defineConfig({
  plugins: [svelte(), tailwindcss()],
  build: { outDir: '../hub/static', emptyOutDir: true },
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: { '/api': { target: hub, changeOrigin: true }, '/media': hub },
  },
});
