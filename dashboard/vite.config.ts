import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev server proxies the API so the dashboard can call /api/* directly.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { '/api': 'http://127.0.0.1:8000' },
  },
  build: {
    rollupOptions: {
      output: { manualChunks: { charts: ['recharts'], graph: ['cytoscape'], react: ['react', 'react-dom', 'react-router-dom'] } },
    },
  },
})
