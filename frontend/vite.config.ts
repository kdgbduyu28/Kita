/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Same origin for the browser in dev too: Vite forwards /api to FastAPI.
    // xfwd sends X-Forwarded-Host, so share links point at the web app like in production.
    proxy: { "/api": { target: process.env.KITA_API_URL ?? "http://localhost:8000", xfwd: true } },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"], // e2e/ belongs to Playwright
    setupFiles: ["./src/test-setup.ts"],
  },
});
