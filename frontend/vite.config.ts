import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server on 19342 (an uncommon port, per the workspace rule), proxying /api to the backend on
// 19341 so the two halves run side by side without CORS surprises during development.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 19342,
    strictPort: true,
    proxy: {
      "/api": { target: "http://127.0.0.1:19341", changeOrigin: true },
      "/healthz": { target: "http://127.0.0.1:19341", changeOrigin: true },
    },
  },
  build: {
    outDir: "dist",
    sourcemap: false,
    chunkSizeWarningLimit: 900,
  },
});
