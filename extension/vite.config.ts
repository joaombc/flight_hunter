import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The dashboard page. The content and background scripts are built by vite.scripts.config.ts.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  base: "./",
  build: { outDir: "dist", rollupOptions: { input: "dashboard.html" } },
  server: { port: 5173, strictPort: true, host: "127.0.0.1" },
  test: { environment: "jsdom", include: ["tests/**/*.test.{ts,tsx}"] },
});
