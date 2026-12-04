/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

// In development the browser talks only to Vite (http://localhost:5173), which
// proxies /api to FastAPI. No CORS setup, and no backend URL is baked into code.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const apiTarget = env.API_PROXY_TARGET || "http://localhost:8000";
  return {
    plugins: [react(), tailwindcss()],
    server: {
      port: 5173,
      host: env.VITE_HOST || "localhost",
      proxy: { "/api": { target: apiTarget, changeOrigin: true } },
    },
    preview: { port: 4173, proxy: { "/api": { target: apiTarget, changeOrigin: true } } },
    build: {
      sourcemap: true,
      // MapLibre GL alone is ~1 MB minified (300 kB gzip) and is loaded lazily.
      chunkSizeWarningLimit: 1200,
      rollupOptions: {
        output: {
          // Keep the large map and chart libraries in their own cacheable chunks.
          manualChunks(id: string) {
            if (id.includes("maplibre-gl")) return "maplibre";
            if (id.includes("recharts") || id.includes("d3-")) return "charts";
            if (id.includes("node_modules")) return "vendor";
          },
        },
      },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      css: false,
      coverage: {
        provider: "v8",
        include: ["src/**/*.{ts,tsx}"],
        // generated API types, test helpers and the MapLibre canvas (needs WebGL, covered by the smoke test)
        exclude: ["src/api/schema.ts", "src/test/**", "src/**/*.test.{ts,tsx}", "src/main.tsx", "src/vite-env.d.ts"],
        reporter: ["text-summary", "html"],
        thresholds: { lines: 60, statements: 60 },
      },
    },
  };
});
