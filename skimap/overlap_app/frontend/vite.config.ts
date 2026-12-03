import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// Localhost only: the API is overlap_app.backend.server on :8797.
export default defineConfig({
  plugins: [react()],
  server: { port: 5178 },
  test: { environment: "jsdom" },
});
