// orval: the typed client of the portal API (docs/contracts/api/web.md, 4.1).
//
// Input: the committed OpenAPI document of the portal. Inside the build stages it sits at
// /api-contract/portal.openapi.json, next to /web; in the repository at
// portal/api-contract/portal.openapi.json, next to portal/web. The same relative path
// works in both places.
//
// Output: src/api/generated/ (committed). Every call goes through src/api/http.ts, which
// adds same-origin credentials, the CSRF header and the error handling.
//
//   npm run api:generate   write the client again
//   npm run api:check      write it into a second folder and compare (test WEB-02)
//
// IFP_API_OUT changes the output folder; only scripts/api-check.mjs sets it, to a folder
// at the same depth, so the import of src/api/http.ts reads the same.

import { readFileSync } from "node:fs";

const target = process.env.IFP_API_OUT ?? "src/api/generated";

const METHODS = ["get", "put", "post", "delete", "options", "head", "patch", "trace"];

/**
 * The committed document gives the relay paths of the steward and oversight areas
 * (GET, POST and DELETE on one view) one operationId for three operations, which an
 * OpenAPI validator refuses. Each operationId that is used more than once becomes
 * `<operationId>_<method>`. Nothing else is changed.
 */
function uniqueOperationIds(doc) {
  const seen = new Map();
  for (const item of Object.values(doc.paths ?? {})) {
    for (const method of METHODS) {
      const id = item[method]?.operationId;
      if (id) seen.set(id, (seen.get(id) ?? 0) + 1);
    }
  }
  for (const item of Object.values(doc.paths ?? {})) {
    for (const method of METHODS) {
      const op = item[method];
      if (op?.operationId && seen.get(op.operationId) > 1) {
        op.operationId = `${op.operationId}_${method}`;
      }
    }
  }
  return doc;
}

const doc = uniqueOperationIds(
  JSON.parse(readFileSync(new URL("../api-contract/portal.openapi.json", import.meta.url), "utf8")),
);

export default {
  portal: {
    input: {
      target: doc,
    },
    output: {
      mode: "split",
      target: `${target}/portal.ts`,
      schemas: `${target}/model`,
      client: "fetch",
      baseUrl: "",
      clean: true,
      prettier: false,
      override: {
        mutator: {
          path: "src/api/http.ts",
          name: "portalFetch",
        },
      },
    },
  },
};
