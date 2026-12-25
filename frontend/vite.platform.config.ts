// The hosted platform (docs/platform.md): a static site that talks to Supabase.

import { cpSync, mkdirSync } from "node:fs";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Python for the browser is served from our own site, not from a CDN.
const PYODIDE = [
  "pyodide.asm.mjs",
  "pyodide.asm.wasm",
  "pyodide-lock.json",
  "python_stdlib.zip",
];
mkdirSync("platform/public/pyodide", { recursive: true });
for (const f of PYODIDE) cpSync(`node_modules/pyodide/${f}`, `platform/public/pyodide/${f}`);

export default defineConfig({
  root: "platform",
  base: "./", // works in any folder of any site
  plugins: [react()],
  optimizeDeps: { exclude: ["pyodide"] },
  worker: { format: "es" },
  build: { outDir: "../dist-platform", emptyOutDir: true, chunkSizeWarningLimit: 4000 },
  server: { port: 5180, strictPort: true, fs: { allow: ["../.."] } }, // the Python code is there
  preview: { port: 5180, strictPort: true },
});
