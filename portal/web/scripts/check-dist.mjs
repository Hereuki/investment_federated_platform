// WB9 and web.md 4.2: the built files are the same for both cells and call nothing else.
// - dist/ holds index.html, favicon.svg and assets/<name>.<hash>.(js|css|woff2|woff) only
//   (the fonts since branch 38: Inter comes with the page);
// - no file names a portal port, localhost or another address to call;
// - index.html loads nothing from another origin;
// - a style sheet names no address at all: every url() is a file of this site (/assets/... or
//   a data: image), and there is no @import (branch 38: fonts, styles).
//
//   node scripts/check-dist.mjs        (after npm run build)

import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";

const DIST = "dist";
const problems = [];

function files(dir) {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? files(path) : [path];
  });
}

const all = files(DIST).map((f) => relative(DIST, f).replaceAll("\\", "/"));
for (const name of all) {
  if (!(name === "index.html" || name === "favicon.svg" || /^assets\/[\w-]+\.[\w-]{8,}\.(js|css|woff2|woff)$/.test(name))) {
    problems.push(`unexpected file in dist/: ${name}`);
  }
}
for (const required of ["index.html", "favicon.svg"]) {
  if (!all.includes(required)) problems.push(`missing dist/${required}`);
}
if (!all.some((n) => n.endsWith(".js"))) problems.push("no script in dist/assets");

// Strings that name another origin but are never requested: XML namespaces (www.w3.org),
// links in library error messages (react.dev, reactrouter.com, github.com) and the dummy
// base React Router parses relative paths against (http://localhost, no port). And the platform's
// ontology namespace (https://ifp.example, a name, not a host: generated-layout.md), which the
// steward query console writes in its example query's PREFIX line (branch 31). And, since the
// Graph tab (branch 36): the namespace of the ELK layout library's own option names
// (http://www.eclipse.org), the link in the bundler's error message for a chunk that cannot be
// loaded (https://rolldown.rs), and React Flow's attribution link and the links in its error
// messages (https://reactflow.dev): a link a person may follow, never a request of the page. And,
// since the Mantine components (branch 38): the link in Mantine's error message for a theme with a
// wrong primary colour (https://mantine.dev).
const NEVER_REQUESTED = new Set([
  "https://ifp.example",
  "http://www.w3.org",
  "https://react.dev",
  "https://reactrouter.com",
  "https://github.com",
  "http://localhost",
  "http://www.eclipse.org",
  "https://rolldown.rs",
  "https://reactflow.dev",
  "https://mantine.dev",
]);
const FORBIDDEN = [
  [/localhost:\d+/i, "a localhost address with a port"],
  [/:808[0-2]\b/, "a front-door port"],
  [/\b(?:portal|keycloak)-(?:eu|us)\b/, "an internal service name"],
];
const fonts = all.filter((n) => /\.woff2?$/.test(n));
if (!fonts.some((n) => n.startsWith("assets/inter-") && n.endsWith(".woff2"))) problems.push("no bundled Inter font in dist/assets");
for (const name of all.filter((n) => !fonts.includes(n))) {
  const text = readFileSync(join(DIST, name), "utf8");
  for (const [pattern, what] of FORBIDDEN) {
    const m = pattern.exec(text);
    if (m) problems.push(`${name} names ${what}: "${m[0]}"`);
  }
  for (const m of text.matchAll(/https?:\/\/[\w.-]+(?::\d+)?/gi)) {
    if (!NEVER_REQUESTED.has(m[0])) problems.push(`${name} names an address of another origin: "${m[0]}"`);
  }
}

for (const name of all.filter((n) => n.endsWith(".css"))) {
  const text = readFileSync(join(DIST, name), "utf8");
  if (/@import\b/.test(text)) problems.push(`${name} imports another style sheet`);
  for (const m of text.matchAll(/url\(\s*(['"]?)([^'")]+)\1\s*\)/g)) {
    const target = m[2];
    if (!(target.startsWith("/assets/") || target.startsWith("data:image/") || target.startsWith("#"))) {
      problems.push(`${name} loads ${target}, not a file of this site`);
    }
  }
}

const index = readFileSync(join(DIST, "index.html"), "utf8");
for (const m of index.matchAll(/(?:src|href)="([^"]+)"/g)) {
  if (!m[1].startsWith("/")) problems.push(`index.html loads ${m[1]}, not a path of this site`);
}

if (problems.length > 0) {
  for (const p of problems) console.error(`dist check: ${p}`);
  process.exit(1);
}
console.log(
  `dist check: ${all.length} files (${fonts.length} font files); same for both cells; nothing from another origin`,
);
