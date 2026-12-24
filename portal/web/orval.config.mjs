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

// Each operation of the committed document has its own operationId: the steward and oversight
// relays have one view per method since branch 31 (portal/api/stewardship/api.py), so the
// document is read as it is, without renaming.
const doc = JSON.parse(readFileSync(new URL("../api-contract/portal.openapi.json", import.meta.url), "utf8"));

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
