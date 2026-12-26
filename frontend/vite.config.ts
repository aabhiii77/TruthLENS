import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const { TRUTHLENS_VITE_API_PORT = '8000' } = loadEnv(mode, '.', 'TRUTHLENS_VITE_')
  const apiPort = Number(TRUTHLENS_VITE_API_PORT)
  if (!Number.isInteger(apiPort) || apiPort < 1 || apiPort > 65535) {
    throw new Error('TRUTHLENS_VITE_API_PORT must be a valid loopback port')
  }

  return {
    plugins: [react(), tailwindcss()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': {
          target: `http://127.0.0.1:${apiPort}`,
          changeOrigin: true,
        },
      },
    },
    preview: { host: '127.0.0.1', port: 4173, strictPort: true },
  }
})
