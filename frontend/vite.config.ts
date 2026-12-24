import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API runs on :8230 (manage.py runserver 8230); the dev server proxies /api to it.
const API = process.env.API_PROXY_TARGET ?? "http://127.0.0.1:8230";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5241,
    strictPort: true,
    proxy: { "/api": API, "/healthz": API },
  },
});
