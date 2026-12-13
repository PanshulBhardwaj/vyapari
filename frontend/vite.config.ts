import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// The API is reached through a same-origin proxy so the refresh cookie stays httpOnly + SameSite=Strict.
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5173, proxy: { "/api": { target: "http://localhost:8000", changeOrigin: false } } },
  preview: { port: 5173, proxy: { "/api": { target: "http://localhost:8000" } } },
});
