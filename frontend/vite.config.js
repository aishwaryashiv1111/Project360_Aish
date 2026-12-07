import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// In dev (and in GitHub Codespaces) the UI on :5173 proxies /api to the FastAPI backend on :8000,
// so only one forwarded port is needed in the browser.
export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 900 },
  server: {
    port: 5173,
    host: '0.0.0.0',
    allowedHosts: ['.app.github.dev', '.githubpreview.dev', 'localhost'],
    proxy: { '/api': { target: process.env.API_URL || 'http://localhost:8000', changeOrigin: true } },
  },
})
