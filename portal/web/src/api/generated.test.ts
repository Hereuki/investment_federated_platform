// The typed client (web.md 4.1, design 6.3). WEB-02 itself, "regenerated from the committed
// OpenAPI document, no difference", is `npm run api:check` (scripts/api-check.mjs), run in
// the test stage of portal/web/Dockerfile. These tests check what the committed client calls.
import { describe, expect, it } from "vitest";
import { API_BASE, safeNext, signInUrl, trustedEventsUrl, turnEventsUrl } from "./base";
import * as client from "./generated/portal";

describe("the generated client", () => {
  const urlBuilders = Object.entries(client).filter(
    (entry): entry is [string, (...args: string[]) => string] => /^get\w+Url$/.test(entry[0]) && typeof entry[1] === "function",
  );

  it("has the calls of the slice", () => {
    for (const name of [
      "accountsApiMe",
      "accountsApiLogout",
      "contextsApiListContexts",
      "contextsApiRememberContext",
      "contextsApiSuggestions",
      "askApiCreateTurn",
      "askApiReadTurn",
      "askApiCancelTurn",
      "conversationsApiGetConversation",
    ]) {
      expect(typeof (client as Record<string, unknown>)[name]).toBe("function");
    }
  });

  it("only builds paths under the relative API base: same origin, no address, no port", () => {
    expect(urlBuilders.length).toBeGreaterThan(15);
    for (const [name, build] of urlBuilders) {
      const url = build("x", "y");
      expect(url.startsWith(`${API_BASE}/`), `${name} -> ${url}`).toBe(true);
      expect(url).not.toMatch(/^[a-z]+:|^\/\//i);
    }
  });
});

describe("addresses the page builds itself", () => {
  it("sign-in is a path of this site with a safe next", () => {
    expect(signInUrl("/ask")).toBe("/api/v1/auth/login?next=%2Fask");
    expect(signInUrl("/ask", true)).toBe("/api/v1/auth/login?fresh=1&next=%2Fask");
    expect(safeNext("//evil.example/x")).toBe("/");
    expect(safeNext("/\\evil.example")).toBe("/");
    expect(safeNext("https://evil.example")).toBe("/");
    expect(safeNext(null)).toBe("/");
    expect(safeNext("/c/cnv_1")).toBe("/c/cnv_1");
  });

  it("the events address is taken from the portal only if it is a path of this API", () => {
    expect(turnEventsUrl("trn_1")).toBe("/api/v1/turns/trn_1/events");
    expect(trustedEventsUrl("/api/v1/turns/trn_1/events", "trn_1")).toBe("/api/v1/turns/trn_1/events");
    expect(trustedEventsUrl("http://elsewhere.example/api/v1/turns/trn_1/events", "trn_1")).toBe("/api/v1/turns/trn_1/events");
    expect(trustedEventsUrl("/api/v1//elsewhere", "trn_1")).toBe("/api/v1/turns/trn_1/events");
    expect(trustedEventsUrl(undefined, "trn_1")).toBe("/api/v1/turns/trn_1/events");
  });
});
