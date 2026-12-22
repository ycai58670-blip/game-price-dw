import { defineConfig } from 'vite'
export default defineConfig(({ mode }) => ({
  base: './',
  publicDir: mode === 'demo' ? '.demo' : '.feeds',
  build: {
    outDir: mode === 'demo' ? 'dist-demo' : 'dist',
    chunkSizeWarningLimit: 800,
  },
}))
