import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// The pages are served by the front door (edge) from the site root, from /srv/web
// (docs/contracts/api/web.md, section 3): dist/ holds index.html,
// assets/<name>.<hash>.js, assets/<name>.<hash>.css and favicon.svg (from public/).
// No proxy for the development server: in profile "dev" the front door still passes /api/*
// to the portal. No environment variable is read: one build serves both cells.
export default defineConfig({
  plugins: [react()],
  envPrefix: "IFP_WEB_NEVER_",
  build: {
    outDir: "dist",
    assetsDir: "assets",
    sourcemap: false,
    assetsInlineLimit: 0,
    rolldownOptions: {
      output: {
        entryFileNames: "assets/[name].[hash].js",
        // A chunk named after a file with dots in its name (such as elkjs/lib/elk.bundled.js)
        // keeps the form <name>.<hash>.js: the dots of its name become dashes.
        chunkFileNames: (chunk) => `assets/${chunk.name.replace(/[^\w-]/g, "-")}.[hash].js`,
        assetFileNames: "assets/[name].[hash][extname]",
      },
    },
  },
  test: {
    environment: "jsdom",
    // A test may take 20 s, not 5 s: the first test of a file renders the whole application cold,
    // with Mantine (branch 38), and the build machine is often loaded. Waits inside a test stay at
    // 5 s (src/test/setup.ts).
    testTimeout: 20_000,
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
  },
});
