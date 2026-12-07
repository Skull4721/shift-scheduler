/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The API runs on 8123; the UI dev/preview server on 8133.
const api = process.env.API_URL ?? "http://127.0.0.1:8123";

export default defineConfig({
  plugins: [react()],
  server: { port: 8133, strictPort: true, proxy: { "/api": api } },
  preview: { port: 8133, strictPort: true, proxy: { "/api": api } },
  test: { environment: "node", include: ["src/**/*.test.ts"] },
});
