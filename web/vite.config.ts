import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: requests to /api/* are proxied to the FastAPI app (default :8000).
// Production: set VITE_API_BASE to the API origin, or serve both behind one proxy.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": {
        target: process.env.MFGR_API ?? "http://localhost:8000",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
    },
  },
  build: { chunkSizeWarningLimit: 1200 },
});
