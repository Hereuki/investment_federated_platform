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
        // A chunk named after a file with dots (elkjs/lib/elk.bundled.js, loaded by the Graph
        // tab) keeps the form <name>.<hash>.js: the dots of its name become dashes.
        chunkFileNames: (chunk) => `assets/${chunk.name.replace(/[^\w-]/g, "-")}.[hash].js`,
        assetFileNames: "assets/[name].[hash][extname]",
      },
    },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
    setupFiles: ["src/test/setup.ts"],
  },
});
