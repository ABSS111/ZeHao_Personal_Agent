import { defineConfig, loadEnv } from "vite";
import vue from "@vitejs/plugin-vue";

export default defineConfig(({ mode }) => {
  // ① 后端地址仅由本地开发服务器读取，不把模型密钥或服务端配置打包到浏览器。
  const env = loadEnv(mode, process.cwd(), "BACKEND_");
  return {
    plugins: [vue()],
    server: {
      port: 5173,
      strictPort: true,
      // ② 开发与本地预览复用该 API 转发规则，不依赖 Nginx。
      proxy: {
        "/api": {
          target: env.BACKEND_URL || "http://127.0.0.1:8000",
          changeOrigin: true,
          rewrite: (path) => path.replace(/^\/api/, ""),
        },
      },
    },
    preview: { port: 4173, strictPort: true },
  };
});
