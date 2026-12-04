/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

// Em dev, /api é encaminhado para o FastAPI local (make dev-api, porta 8000).
// Com VITE_API_MOCK=1 (npm run dev:mock) a UI usa a API simulada em src/mocks (sem backend).
export default defineConfig({
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  server: {
    port: 5173,
    proxy: { "/api": "http://localhost:8000" },
    // permite importar contracts/state-machine.json (usado só pelo mock)
    fs: { allow: ["../.."] },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.ts"],
    css: false,
    env: { VITE_API_MOCK: "1" },
    // Folga para runners de CI lentos (testes de interação digitam bastante); não afeta testes que passam.
    testTimeout: 20_000,
  },
});
