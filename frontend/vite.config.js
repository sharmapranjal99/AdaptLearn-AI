import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// The dev server proxies /api to the FastAPI backend, so no CORS setup is needed locally.
// 127.0.0.1 (not "localhost"): uvicorn listens on IPv4 only, while Node may try IPv6 ::1 first.
const BACKEND_URL = process.env.VITE_BACKEND_URL || 'http://127.0.0.1:8000'

// When the backend is down, Vite's proxy would answer "500" with an empty body, which the UI
// can only show as "Request failed with status code 500". Answer with a clear 502 JSON error
// in the backend's error format instead.
function backendUnreachable(proxy) {
  proxy.on('error', (err, req, res) => {
    if (!res || res.headersSent || typeof res.writeHead !== 'function') return
    res.writeHead(502, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify({
      error: {
        code: 'backend_unreachable',
        message: `Cannot reach the backend API at ${BACKEND_URL}. Start it from the backend folder with: ` +
          '.\\.venv\\Scripts\\Activate.ps1; uvicorn app.main:app --reload --port 8000',
        details: { reason: err.code || err.message },
      },
    }))
  })
}

export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    rollupOptions: {
      output: {
        manualChunks: {
          react: ['react', 'react-dom', 'react-router-dom'],
          charts: ['recharts'],
          markdown: ['react-markdown', 'remark-gfm'],
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: { '/api': { target: BACKEND_URL, changeOrigin: true, configure: backendUnreachable } },
  },
})
