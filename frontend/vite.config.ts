import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Dev proxy mirrors the APIM/ingress routing: /api/<service>/... -> service
const target = (port: number) => ({
  target: `http://localhost:${port}`,
  changeOrigin: true,
  rewrite: (p: string) => p.replace(/^\/api\/[a-z]+/, ""),
});

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api/users": target(8001),
      "/api/policies": target(8002),
      "/api/claims": target(8003),
      "/api/payments": target(8004),
      "/api/notifications": target(8005),
      "/api/ai": target(8006),
    },
  },
  build: { sourcemap: false, chunkSizeWarningLimit: 1500 },
});
