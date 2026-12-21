import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

const proxy = { '/api': process.env.SAMARIUM_API_URL ?? 'http://127.0.0.1:8000' }

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { proxy },     // development and `vite preview` only: forwards /api to a local backend. Deployed builds call VITE_API_BASE_URL.
  preview: { proxy },
  build: {
    sourcemap: false,
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined
          if (id.includes('d3-') || id.includes('internmap')) return 'd3'   // shared by the graph and the charts
          if (id.includes('@xyflow')) return 'graph'
          if (id.includes('recharts') || id.includes('victory-vendor')) return 'charts'
          if (/node_modules\/(react|react-dom|scheduler)\//.test(id)) return 'react'
          return undefined
        },
      },
    },
  },
})
