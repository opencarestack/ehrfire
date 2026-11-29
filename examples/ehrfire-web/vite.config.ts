import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 3100,
    strictPort: true,
    proxy: {
      "/fhir": { target: "http://localhost:8001", changeOrigin: false },
    },
  },
});
