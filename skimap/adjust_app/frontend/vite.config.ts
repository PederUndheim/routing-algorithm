import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Localhost only: the API is adjust_app.backend.server on :8793.
export default defineConfig({
  plugins: [react()],
  server: { port: 5177 },
  test: { environment: "jsdom" },
});
