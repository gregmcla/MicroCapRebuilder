import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    host: "127.0.0.1", // audit 9.1: localhost only — `host: true` binds all interfaces and
    // hands the LAN the unauthenticated API through the /api proxy below.
    proxy: {
      "/api": {
        // VITE_API_TARGET lets an isolated worktree point at its own API
        // instance (e.g. 8002) without touching the production default.
        target: process.env.VITE_API_TARGET || "http://localhost:8001",
        changeOrigin: true,
      },
    },
  },
});
