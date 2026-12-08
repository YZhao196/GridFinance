import { defineConfig } from "vite";
import preact from "@preact/preset-vite";

// The build lands inside the Python package so the app serves it with no Node at runtime.
export default defineConfig({
  plugins: [preact()],
  build: {
    outDir: "../finance_tool/static",
    emptyOutDir: true,
    target: "es2022",
    rollupOptions: { output: { entryFileNames: "assets/gridfinance-[hash].js", chunkFileNames: "assets/chunk-[hash].js" } },
  },
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000", "/webhooks": "http://127.0.0.1:8000" } },
});
