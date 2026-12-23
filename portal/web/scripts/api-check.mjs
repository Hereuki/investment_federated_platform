// WEB-02: the committed typed client equals a client written again from the committed
// OpenAPI document. Writes the client into src/api/.generated-check (same depth as
// src/api/generated, so the import of src/api/http.ts reads the same), compares every file
// byte for byte, and removes the folder again. Exit code 1 on any difference.
//
//   npm run api:check

import { execFileSync } from "node:child_process";
import { existsSync, readdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const COMMITTED = "src/api/generated";
const FRESH = "src/api/.generated-check";

function files(dir) {
  if (!existsSync(dir)) return [];
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

rmSync(FRESH, { recursive: true, force: true });
let failed = false;
try {
  execFileSync(join("node_modules", ".bin", "orval"), ["--config", "orval.config.mjs"], {
    env: { ...process.env, IFP_API_OUT: FRESH },
    stdio: ["ignore", "ignore", "inherit"],
  });
  const committed = new Map(files(COMMITTED).map((f) => [relative(COMMITTED, f), f]));
  const fresh = new Map(files(FRESH).map((f) => [relative(FRESH, f), f]));
  for (const [name, path] of fresh) {
    if (!committed.has(name)) {
      console.error(`WEB-02: ${COMMITTED}/${name} is missing from the committed client`);
      failed = true;
    } else if (!readFileSync(path).equals(readFileSync(committed.get(name)))) {
      console.error(`WEB-02: ${COMMITTED}/${name} differs from the generated one`);
      failed = true;
    }
  }
  for (const name of committed.keys()) {
    if (!fresh.has(name)) {
      console.error(`WEB-02: ${COMMITTED}/${name} is not generated from the document any more`);
      failed = true;
    }
  }
  if (fresh.size === 0) {
    console.error("WEB-02: orval wrote no file");
    failed = true;
  }
  if (!failed) {
    console.log(`WEB-02: the committed client (${committed.size} files) equals the generated one`);
  }
} finally {
  rmSync(FRESH, { recursive: true, force: true });
}
if (failed) {
  console.error("Run `npm run api:generate` and commit src/api/generated.");
  process.exit(1);
}
