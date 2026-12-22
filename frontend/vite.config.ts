import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const api = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 4000 }, // Monaco is large
  server: {
    port: 5173,
    strictPort: true, // the API accepts this origin only
    proxy: { "/api": api, "/socket.io": { target: api, ws: true } },
  },
});
