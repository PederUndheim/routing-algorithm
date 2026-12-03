import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

// The corridor images, index and outlines are this app's own (prepare.py),
// in public/. The Pages base (/routing-algorithm/kvalitetssjekk/) is passed on the
// command line by the deploy workflow, so the dev server serves from the root.
export default defineConfig({
  plugins: [react()],
  server: { port: 5179 },
  test: { environment: "jsdom" },
});
