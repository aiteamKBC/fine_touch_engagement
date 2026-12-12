/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv, type Plugin } from "vite";

// Same-origin topology (T018). On the cloud server a reverse proxy serves the built SPA and
// routes /api and /ws to Django. The Vite dev server is OPTIONAL tooling (not the normal
// workflow, T016 rev. 2026-12-12): it proxies /api and /ws to the backend named by
// FTEC_DEV_BACKEND_URL in the repository-root .env. There is no default backend, so the dev
// server never silently targets a local Django. Only FTEC_DEV_* variables are read here and
// none of them reach the browser bundle.
const BACKEND = loadEnv("", "..", "FTEC_DEV_").FTEC_DEV_BACKEND_URL;

const requireExplicitBackend: Plugin = {
  name: "ftec-require-explicit-backend",
  // Dev server only: not for builds and not for Vitest (which runs its own server in "test" mode).
  apply: (_config, { command, mode }) => command === "serve" && mode !== "test",
  configureServer() {
    if (!BACKEND) {
      throw new Error(
        "FTEC_DEV_BACKEND_URL is not set. The dev server needs an explicit backend (see Engineering/ENVIRONMENTS.md).",
      );
    }
  },
};

export default defineConfig({
  plugins: [react(), tailwindcss(), requireExplicitBackend],
  server: {
    host: "localhost",
    port: 5173,
    strictPort: true,
    proxy: BACKEND
      ? { "/api": { target: BACKEND }, "/ws": { target: BACKEND, ws: true } }
      : undefined,
  },
  preview: { host: "localhost", port: 4173, strictPort: true },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    restoreMocks: true,
  },
});
