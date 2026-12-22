import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The pages are served by the front door (edge) from the site root.
// Tests run in plain Node: the placeholder page is rendered to a string.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "dist",
    sourcemap: false,
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
