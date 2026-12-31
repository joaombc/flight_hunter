import { defineConfig } from "vite";

// A content script cannot use import statements, so it is bundled into one classic script.
export default defineConfig({
  publicDir: false,
  build: {
    outDir: "dist",
    emptyOutDir: false,
    lib: { entry: "src/content.ts", formats: ["iife"], name: "flightHunter", fileName: () => "content.js" },
  },
});
