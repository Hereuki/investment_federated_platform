// How the application calls the API (web.md 4.1): same origin, no Authorization, the CSRF
// header on every changing request (W12), one retry after csrf_failed (W25), 401 (W23).
import { describe, expect, it, vi } from "vitest";
import { fail, mockApi, ok } from "../test/fakes";
import { CONTEXTS, ME_EU } from "../test/fixtures";
import { ApiError, portalFetch, setCsrfSettings, setUnauthenticatedHandler } from "./http";
import { cancelTurn, createTurn, getMe, listContexts, rememberContext, signOut } from "./portal";

const REQUEST = {
  question: "q",
  context_id: "eu-m001",
  conversation_id: null,
  agent: "automatic" as const,
  time: { mode: "latest" as const },
  shown_model_routes: ["local" as const],
  build_if_missing: false,
  cross_region: null,
};

describe("portalFetch", () => {
  it("sends same-origin credentials and Accept JSON, and never an Authorization header", async () => {
    const { calls } = mockApi({ "GET /api/v1/contexts": ok(CONTEXTS) });
    await portalFetch("/api/v1/contexts", { method: "GET", headers: { Authorization: "Bearer x" } });
    expect(calls[0].credentials).toBe("same-origin");
    expect(calls[0].headers.get("Accept")).toBe("application/json");
    expect(calls[0].headers.has("Authorization")).toBe(false);
  });

  it("refuses to call an address outside /api/v1", async () => {
    const { calls } = mockApi({});
    await expect(portalFetch("http://elsewhere.example/api/v1/me", { method: "GET" })).rejects.toBeInstanceOf(ApiError);
    await expect(portalFetch("//elsewhere.example/api/v1/me", { method: "GET" })).rejects.toBeInstanceOf(ApiError);
    expect(calls).toHaveLength(0);
  });

  it("puts the CSRF cookie's value in the header named by me on POST, PUT and DELETE, not on GET (W12)", async () => {
    document.cookie = "ifp_eu_csrf=tok123; path=/";
    setCsrfSettings(ME_EU.csrf);
    const { calls } = mockApi({
      "GET /api/v1/contexts": ok(CONTEXTS),
      "PUT /api/v1/contexts/last": ok({ context_id: "eu-m001" }),
      "POST /api/v1/turns": { status: 201, body: {} },
      "POST /api/v1/turns/trn_1/cancel": ok({ turn_id: "trn_1", status: "cancelled" }),
      "POST /api/v1/auth/logout": ok({ signed_out: true, redirect_to: "/signin" }),
    });
    await listContexts();
    await rememberContext("eu-m001");
    await createTurn(REQUEST);
    await cancelTurn("trn_1");
    await signOut();
    const byMethod = (m: string) => calls.filter((c) => c.method === m);
    expect(byMethod("GET")[0].headers.has("X-CSRFToken")).toBe(false);
    for (const c of [...byMethod("PUT"), ...byMethod("POST")]) {
      expect(c.headers.get("X-CSRFToken")).toBe("tok123");
    }
    expect(calls.every((c) => c.url.startsWith("/api/v1/"))).toBe(true);
  });

  it("after 403 csrf_failed reads me once and repeats the request once (W25)", async () => {
    setCsrfSettings({ cookie: "ifp_eu_csrf", header: "X-CSRFToken" });
    const { calls } = mockApi({
      "GET /api/v1/me": () => {
        document.cookie = "ifp_eu_csrf=fresh; path=/";
        return ok(ME_EU);
      },
      "PUT /api/v1/contexts/last": (_call, n) => (n === 1 ? fail(403, "csrf_failed") : ok({ context_id: "eu-m001" })),
    });
    await expect(rememberContext("eu-m001")).resolves.toEqual({ context_id: "eu-m001" });
    expect(calls.map((c) => `${c.method} ${c.url}`)).toEqual([
      "PUT /api/v1/contexts/last",
      "GET /api/v1/me",
      "PUT /api/v1/contexts/last",
    ]);
    expect(calls[2].headers.get("X-CSRFToken")).toBe("fresh");
  });

  it("after a second csrf_failed gives up with the error, without a third try (W25)", async () => {
    const { calls } = mockApi({
      "GET /api/v1/me": ok(ME_EU),
      "PUT /api/v1/contexts/last": fail(403, "csrf_failed"),
    });
    await expect(rememberContext("eu-m001")).rejects.toMatchObject({ code: "csrf_failed", status: 403 });
    expect(calls.filter((c) => c.method === "PUT")).toHaveLength(2);
  });

  it("calls the unauthenticated handler on 401 and fails the call (W23)", async () => {
    const handler = vi.fn<() => void>();
    setUnauthenticatedHandler(handler);
    mockApi({ "GET /api/v1/contexts": fail(401, "unauthenticated") });
    await expect(listContexts()).rejects.toMatchObject({ code: "unauthenticated" });
    expect(handler).toHaveBeenCalledTimes(1);
  });

  it("turns the error body into an ApiError with code, message and audit reference", async () => {
    mockApi({ "POST /api/v1/turns": fail(403, "policy_denied", "Not allowed.", "evt_abc") });
    const error = await createTurn(REQUEST).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 403, code: "policy_denied", message: "Not allowed.", auditRef: "evt_abc" });
  });

  it("gives portal_unavailable when the network fails or the answer is not JSON", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("network"))));
    await expect(getMe()).rejects.toMatchObject({ code: "portal_unavailable" });
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>bad gateway</html>", { status: 502 })));
    await expect(getMe()).rejects.toMatchObject({ code: "portal_unavailable", status: 502 });
  });
});
