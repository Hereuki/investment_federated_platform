// The accessibility check of branch 38, level L1: axe-core (MPL-2.0, a test-only tool) over every
// screen of the portal, in light and in dark, as the whole application draws it against a mocked
// portal. Rules: WCAG 2.0 and 2.1, levels A and AA, plus "tabindex" (no keyboard order other than
// the page's own) and the names of buttons and links (an icon-only button needs a label).
//
// Colour contrast cannot be measured in jsdom (no layout, no computed colours); it is checked on
// the theme's colours themselves, the values the page's CSS variables are made from
// (src/theme/theme.test.tsx: every text and background pair at least 4.5:1, light and dark).

import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import axe from "axe-core";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Me } from "../api/generated/model";
import { FakeEventSource, fail, mockApi, ok, renderApp } from "../test/fakes";
import {
  CONTEXTS,
  CONVERSATION_ID,
  conversation,
  ME_EU,
  ME_SIGNED_OUT,
  STREAM,
  SUGGESTIONS,
  TURN_ID,
  turnRead,
} from "../test/fixtures";

const RULES: axe.RunOptions = {
  runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
  rules: {
    // jsdom draws nothing: contrast is checked on the palette (theme.test.tsx)
    "color-contrast": { enabled: false },
    tabindex: { enabled: true },
  },
  resultTypes: ["violations"],
};

async function violations(): Promise<string[]> {
  const result = await axe.run(document.body, RULES);
  return result.violations.flatMap((v) =>
    v.nodes.map((n) => `${v.id}: ${v.help} -> ${n.target.join(" ")} ${n.failureSummary ?? ""}`),
  );
}

const SCHEMES = ["light", "dark"] as const;

const ME_CARL: Me = {
  ...ME_EU,
  user: { sub: "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c60", username: "carl.compliance", display_name: "Carl Compliance", job_roles: ["compliance-officer"] },
  areas: { steward: true, oversight: true },
};

const SUMMARY = {
  conversation_id: CONVERSATION_ID,
  title: "Risk agent - Mandate M-EU-001 (EU) - 21 Dec 2026",
  context_id: "eu-m001",
  agent: "risk",
  time: { mode: "latest" },
  turn_count: 2,
  created_at: "2026-12-21T09:14:40Z",
  last_turn_at: "2026-12-21T09:31:12Z",
  archived: false,
};
const page = (items: unknown[]) => ok({ items, next_cursor: null });
const APPROVAL = {
  approval_id: "apr_" + "b".repeat(32), kind: "restriction_add", cell: "eu", status: "pending",
  requested_by: "5b4a3c2d-1e0f-4a9b-8c7d-6e5f4a3b2c1d", requested_at: "2026-12-21T10:02:11Z",
  request_auth_time: "2026-12-21T09:58:40Z", target: { entities: [{ class: "ifp:Issuer", id: "ISS-GL-0007" }] },
  reason_code: "investigation", decided_by: null, decided_at: null, decision_auth_time: null, valid_until: null, used_at: null,
};

function api(me: Me = ME_EU) {
  return mockApi({
    "GET /api/v1/me": ok(me),
    "GET /api/v1/contexts": ok(CONTEXTS),
    "GET /api/v1/contexts/eu-m001/suggestions": ok(SUGGESTIONS),
    "GET /api/v1/conversations?archived=false": page([SUMMARY]),
    "GET /api/v1/conversations?archived=false&context_id=eu-m001": page([SUMMARY]),
    [`GET /api/v1/conversations/${CONVERSATION_ID}`]: ok(conversation("answered")),
    [`GET /api/v1/turns/${TURN_ID}`]: ok(turnRead()),
    "GET /api/v1/library/pins": page([
      { turn_id: TURN_ID, conversation_id: CONVERSATION_ID, title: SUMMARY.title, context_id: "eu-m001", agent: "risk", pinned_at: "2026-12-21T09:22:00Z" },
    ]),
    "POST /api/v1/turns": fail(403, "policy_denied", "No.", "evt_0123"),
    "GET /api/v1/steward/glossary?limit=50": page([
      { term: "ifp:Issuer", kind: "class", label: "Issuer", definition: "A legal entity that issues securities.", domain: "instruments", fibo_iri: null },
    ]),
    "GET /api/v1/steward/data-products?limit=200": page([
      { product_id: "alternative.esg_scores", owner: "alternative-data", contract_version: "1.0.0", quality: { score: "0.950", target: "0.980", below_target: true }, freshness: { freshness_ok: true, last_loaded_at: null } },
    ]),
    "GET /api/v1/steward/contracts": page([
      { contract: "risk", version: "1.0.0", caller: "agent", display_name: "Risk agent", projection: "risk", purpose: "risk_oversight", surface: "rest", operations: ["holding_totals"], platform_operations: [], max_build_age_hours: 168 },
    ]),
    "GET /api/v1/steward/builds": page([
      { build_id: "b_" + "1".repeat(32), projection: "research", wall_scope: "eu-public", time_mode: "latest", as_of: "2026-12-18", known_at: "2026-12-18T20:00:00Z", status: "live", slot_no: 3, published_at: "2026-12-21T08:40:58Z" },
    ]),
    "GET /api/v1/steward/feedback?limit=100": page([
      { turn_id: "trn_" + "f".repeat(32), rating: "down", category: "stale", incident: false, recorded_at: "2026-12-21T09:20:05Z", audit_ref: "evt_" + "1".repeat(32) },
    ]),
    "GET /api/v1/steward/console/operations": page([{ operation: "cypher", summary: "Read-only Cypher query over a copy of the records; the answer shows when the copy was loaded." }]),
    "GET /api/v1/oversight/approvals": page([APPROVAL]),
    "GET /api/v1/oversight/approvals?limit=200": page([APPROVAL]),
    "GET /api/v1/oversight/restrictions?state=active": ok({
      items: [{ restriction_id: "rst_" + "3".repeat(32), entities: [{ class: "ifp:Issuer", id: "ISS-GL-0042" }], reason_code: "inside_information", added_at: "2026-12-21T10:05:49Z", removed_at: null }],
      next_cursor: null,
      last_restriction_change_at: "2026-12-21T10:05:49Z",
    }),
  });
}

/** A screen: how to reach it and what to wait for before it is checked. */
interface Screen {
  name: string;
  me?: Me;
  path: string;
  ready: () => Promise<unknown>;
  then?: () => Promise<unknown>;
}

const SCREENS: Screen[] = [
  { name: "sign-in", me: ME_SIGNED_OUT, path: "/signin?next=/ask", ready: () => screen.findByRole("link", { name: "Sign in" }) },
  {
    name: "sign-in with an error",
    me: ME_SIGNED_OUT,
    path: "/signin?error=sign_in_failed",
    ready: () => screen.findByText("Sign-in did not succeed. Start again."),
  },
  { name: "context picker", path: "/contexts", ready: () => screen.findByRole("heading", { name: "Where are you working?" }) },
  {
    name: "Ask",
    path: "/ask",
    ready: () => screen.findByRole("region", { name: "Suggested questions" }),
  },
  {
    name: "Ask with a refusal and fixed dates",
    path: "/ask",
    ready: () => screen.findByRole("textbox", { name: "Your question" }),
    then: async () => {
      fireEvent.change(screen.getByRole("combobox", { name: "Time" }), { target: { value: "fixed" } });
      fireEvent.change(screen.getByRole("textbox", { name: "Your question" }), { target: { value: "q" } });
      fireEvent.change(screen.getByLabelText("True as of"), { target: { value: "2026-06-30" } });
      fireEvent.change(screen.getByLabelText("As known on"), { target: { value: "2026-07-15" } });
      fireEvent.click(screen.getByRole("button", { name: "Send" }));
      return screen.findByRole("alert");
    },
  },
  { name: "answer, Facts tab", path: `/c/${CONVERSATION_ID}`, ready: () => screen.findByText("Evidence verified") },
  ...(["Graph", "Time", "Withheld", "Receipt"] as const).map((tab) => ({
    name: `answer, ${tab} tab`,
    path: `/c/${CONVERSATION_ID}`,
    ready: () => screen.findByText("Evidence verified"),
    then: async () => {
      fireEvent.click(screen.getByRole("tab", { name: tab }));
      if (tab !== "Graph") return null;
      const panel = await screen.findByRole("complementary", { name: "Selected node" });
      fireEvent.change(within(panel).getByRole("combobox", { name: "Thing shown here" }), { target: { value: "PRT-EU-M001" } });
      return screen.findByRole("figure", undefined, { timeout: 15_000 });
    },
  })),
  {
    name: "answer, feedback reasons open",
    path: `/c/${CONVERSATION_ID}`,
    ready: () => screen.findByText("Evidence verified"),
    then: async () => fireEvent.click(screen.getByRole("button", { name: "Not helpful" })),
  },
  { name: "History", path: "/history", ready: () => screen.findByRole("link", { name: SUMMARY.title }) },
  { name: "Library", path: "/library", ready: () => screen.findByRole("link", { name: SUMMARY.title }) },
  { name: "Help", path: "/help", ready: () => screen.findByRole("heading", { name: "How to read an answer" }) },
  { name: "an unknown address", path: "/no/such/page", ready: () => screen.findByText("There is no such page") },
  {
    name: "the menu folded into its drawer",
    path: "/help",
    ready: () => screen.findByRole("button", { name: "Open the menu" }),
    then: async () => {
      fireEvent.click(screen.getByRole("button", { name: "Open the menu" }));
      return screen.findByRole("dialog");
    },
  },
  ...[
    ["glossary", "A legal entity that issues securities."],
    ["data-products", "alternative.esg_scores"],
    ["contracts", "Risk agent (risk 1.0.0)"],
    ["builds", "eu-public"],
    ["feedback", "stale"],
    ["console", "Read-only Cypher query over a copy of the records; the answer shows when the copy was loaded."],
    ["approvals", "A compliance officer must approve each request. An approval lasts 30 minutes."],
  ].map(([path, text]) => ({
    name: `steward: ${path}`,
    me: ME_CARL,
    path: `/steward/${path}`,
    ready: () => screen.findByText(text),
  })),
  ...[
    ["approvals", "Open"],
    ["restrictions", "ifp:Issuer ISS-GL-0042"],
    ["audit", "Audit reference look-up"],
  ].map(([path, text]) => ({
    name: `oversight: ${path}`,
    me: ME_CARL,
    path: `/oversight/${path}`,
    ready: () => screen.findByText(text),
  })),
];

class NoResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

describe("accessibility of every screen, light and dark (axe-core, WCAG 2.1 A and AA)", () => {
  beforeEach(() => {
    FakeEventSource.install();
    // What React Flow needs from a browser and jsdom lacks (as in graph.test.tsx).
    if (!("getBBox" in SVGElement.prototype)) {
      Object.defineProperty(SVGElement.prototype, "getBBox", {
        configurable: true,
        value: () => ({ x: 0, y: 0, width: 40, height: 12 }),
      });
    }
    vi.stubGlobal("ResizeObserver", NoResizeObserver);
    vi.stubGlobal(
      "DOMMatrixReadOnly",
      class {
        m22 = 1;
      },
    );
  });

  for (const scheme of SCHEMES) {
    for (const s of SCREENS) {
      it(`${s.name} (${scheme})`, async () => {
        api(s.me);
        renderApp(s.path, scheme);
        await s.ready();
        if (s.then) await s.then();
        await waitFor(() => expect(document.documentElement.getAttribute("data-mantine-color-scheme")).toBe(scheme));
        expect(await violations()).toEqual([]);
      });
    }
  }

  for (const scheme of SCHEMES) {
    it(`a running turn: progress, Cancel and placeholders (${scheme})`, async () => {
      mockApi({
        "GET /api/v1/me": ok(ME_EU),
        "GET /api/v1/contexts": ok(CONTEXTS),
        [`GET /api/v1/conversations/${CONVERSATION_ID}`]: ok(conversation("running")),
      });
      renderApp(`/c/${CONVERSATION_ID}`, scheme);
      await waitFor(() => expect(FakeEventSource.all.length).toBeGreaterThan(0));
      act(() => FakeEventSource.last().emitAll(STREAM.slice(0, 3)));
      await screen.findByRole("button", { name: "Cancel" });
      expect(await violations()).toEqual([]);
    });
  }

  it("no element sets its own keyboard order, and every icon-only button has a name", async () => {
    api();
    renderApp(`/c/${CONVERSATION_ID}`);
    await screen.findByText("Evidence verified");
    expect(document.querySelectorAll("[tabindex]:not([tabindex='0']):not([tabindex='-1'])")).toHaveLength(0);
    const unnamed = [...document.querySelectorAll("button")]
      .filter((button) => (button.getAttribute("aria-label") ?? button.textContent ?? "").trim() === "")
      .map((button) => button.outerHTML.slice(0, 120));
    expect(unnamed).toEqual([]);
  });
});

// ---------------------------------------------------------------------------------------------
// No address of another site in the page (web.md 4.2, branch 38): every src and href of every
// screen is a path of this site, except three links a person may follow and the page never
// fetches: React Flow's attribution, the other cell's portal (me.cells), and a glossary term's
// FIBO counterpart (data of the steward area). The built files are checked too
// (scripts/check-dist.mjs: no url() of another site in a style sheet, the fonts bundled).
// ---------------------------------------------------------------------------------------------

const FOLLOWED_ONLY = [/^https:\/\/reactflow\.dev(\/|$)/, /^http:\/\/localhost:808[01]$/, /^https:\/\/spec\.edmcouncil\.org\//];

function addresses(): string[] {
  const out: string[] = [];
  for (const el of document.querySelectorAll("[src], [href], [srcset], [poster], [data], [action]")) {
    for (const attr of ["src", "href", "srcset", "poster", "data", "action"]) {
      const value = el.getAttribute(attr);
      if (value !== null && !(el.tagName === "OBJECT" && attr !== "data")) out.push(value);
    }
  }
  for (const el of document.querySelectorAll<HTMLElement>("[style]")) {
    for (const m of (el.getAttribute("style") ?? "").matchAll(/url\(\s*['"]?([^'")]+)/g)) out.push(m[1]);
  }
  return out;
}

describe("no address of another site in any screen (branch 38)", () => {
  beforeEach(() => {
    FakeEventSource.install();
    vi.stubGlobal("ResizeObserver", NoResizeObserver);
    vi.stubGlobal(
      "DOMMatrixReadOnly",
      class {
        m22 = 1;
      },
    );
  });

  for (const s of SCREENS) {
    it(`${s.name}`, async () => {
      api(s.me);
      renderApp(s.path);
      await s.ready();
      if (s.then) await s.then();
      const foreign = addresses().filter(
        (a) => !(a.startsWith("/") && !a.startsWith("//")) && !a.startsWith("#") && !FOLLOWED_ONLY.some((allowed) => allowed.test(a)),
      );
      expect(foreign).toEqual([]);
      // no element loads anything at all from another site: no img, script, iframe, link or font
      const loaded = [...document.querySelectorAll("img[src], script[src], iframe[src], link[href], source[src]")]
        .map((el) => el.getAttribute("src") ?? el.getAttribute("href") ?? "")
        .filter((target) => !(target.startsWith("/") && !target.startsWith("//")));
      expect(loaded).toEqual([]);
    });
  }
});
