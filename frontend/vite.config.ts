import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 桌面端管理页：开发时把 /api 代理到 FastAPI（默认 8000）
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_API_BASE ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
});
