// The steward and oversight areas (web.md 5.8, 5.9), rendered as the whole application against a
// mocked portal: each table loads through its relayed path (W11), the all-walls request and the
// console with and without an approved window (W15, WEB-20 as far as the page shows it), the
// request forms and their bodies (W16, WEB-21), the fresh sign-in button (W24), and the refusal
// panel for a hidden area opened by its address (W28).
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { Me } from "../../api/generated/model";
import { relayPath } from "../../api/relay";
import { created, fail, mockApi, ok, renderApp } from "../../test/fakes";
import { CONTEXTS, ME_EU } from "../../test/fixtures";
import { SECOND_PERSON } from "./Oversight";
import { pageNavigation } from "./shared";

const STELLA_SUB = "2c4e6a8b-0d1f-4a3c-8e5b-7d9f1a3c5e70";
const CARL_SUB = "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c60";
const CORA_SUB = "5b4a3c2d-1e0f-4a9b-8c7d-6e5f4a3b2c1d";
const ME_STELLA: Me = {
  ...ME_EU,
  user: { sub: STELLA_SUB, username: "stella.steward", display_name: "Stella Steward", job_roles: ["data-steward"] },
  areas: { steward: true, oversight: false },
};
const ME_CARL: Me = {
  ...ME_EU,
  user: { sub: CARL_SUB, username: "carl.compliance", display_name: "Carl Compliance", job_roles: ["compliance-officer"] },
  areas: { steward: true, oversight: true },
};
const APPROVAL_ID = "apr_7c6b5a4f3e2d1c0b9a8f7e6d5c4b3a29";
const LATER = new Date(Date.now() + 25 * 60 * 1000).toISOString().replace(/\.\d+Z$/, "Z");

const approval = (changes: Record<string, unknown> = {}) => ({
  approval_id: APPROVAL_ID, kind: "all_walls_session", cell: "eu", status: "pending", requested_by: STELLA_SUB,
  requested_at: "2026-12-21T10:02:11Z", request_auth_time: "2026-12-21T09:58:40Z", target: {},
  reason_code: "investigation", decided_by: null, decided_at: null, decision_auth_time: null, valid_until: null,
  used_at: null, ...changes,
});

const facts = (rows: Record<string, string>[]) => ({
  envelope: {
    facts: rows.map((values, n) => ({ fact_id: `env_${"1".repeat(32)}:${n + 1}`, statement: `Row ${n + 1}.`, values })),
    truncated: false,
  },
  verified: true,
  all_walls: rows.some((r) => Object.values(r).some((v) => v.includes("WALLMARK"))),
  all_walls_basis: null,
  session_id: "ses_" + "2".repeat(32),
  audit_ref: "evt_" + "3".repeat(32),
});

const base = (me: Me) => ({ "GET /api/v1/me": ok(me), "GET /api/v1/contexts": ok(CONTEXTS) });

describe("the relay paths (portal.md 7.7)", () => {
  it("keeps a glossary term's colon, encodes other characters and repeats a parameter", () => {
    expect(relayPath("glossary/ifp:Issuer")).toBe("glossary/ifp:Issuer");
    expect(relayPath("builds", { status: ["live", "building"], all_walls: true })).toBe(
      "builds?status=live&status=building&all_walls=true",
    );
    expect(relayPath("glossary", { q: "a b", limit: 5, cursor: null })).toBe("glossary?q=a+b&limit=5");
  });
});

describe("the steward area (5.8, W11)", () => {
  it.each([
    ["/steward/glossary", "GET /api/v1/steward/glossary?limit=50", { items: [{ term: "ifp:Issuer", kind: "class", label: "Issuer", definition: "A legal entity that issues securities.", domain: "instruments", fibo_iri: "https://spec.edmcouncil.org/fibo/x" }], next_cursor: null }, "A legal entity that issues securities."],
    ["/steward/data-products", "GET /api/v1/steward/data-products?limit=200", { items: [{ product_id: "alternative.esg_scores", owner: "alternative-data", contract_version: "1.0.0", quality: { score: "0.950", target: "0.980", below_target: true }, freshness: { freshness_ok: true, last_loaded_at: null } }], next_cursor: null }, "0.950 (target 0.980)"],
    ["/steward/contracts", "GET /api/v1/steward/contracts", { items: [{ contract: "risk", version: "1.0.0", caller: "agent", display_name: "Risk agent", projection: "risk", purpose: "risk_oversight", surface: "rest", operations: ["holding_totals"], platform_operations: ["series_at"], max_build_age_hours: 168 }], next_cursor: null }, "holding_totals, series_at"],
    ["/steward/builds", "GET /api/v1/steward/builds", { items: [{ build_id: "b_" + "1".repeat(32), projection: "research", wall_scope: "eu-public", time_mode: "latest", as_of: "2026-12-18", known_at: "2026-12-18T20:00:00Z", status: "live", slot_no: 3, published_at: "2026-12-21T08:40:58Z" }], next_cursor: null }, "eu-public"],
    ["/steward/feedback", "GET /api/v1/steward/feedback?limit=100", { items: [{ turn_id: "trn_" + "f".repeat(32), rating: "down", category: "stale", incident: false, recorded_at: "2026-12-21T09:20:05Z", audit_ref: "evt_" + "1".repeat(32) }], next_cursor: null }, "stale"],
  ])("%s loads its table through the relay", async (route, call, body, shown) => {
    const { calls } = mockApi({ ...base(ME_STELLA), [call]: ok(body) });
    renderApp(route);
    expect(await screen.findByText(shown)).toBeTruthy();
    expect(calls.some((c) => `${c.method} ${c.url}` === call && c.credentials === "same-origin")).toBe(true);
    expect(calls.every((c) => !c.headers.has("Authorization"))).toBe(true);
  });

  it("the feedback queue has no text column", async () => {
    mockApi({ ...base(ME_STELLA), "GET /api/v1/steward/feedback?limit=100": ok({ items: [], next_cursor: null }) });
    renderApp("/steward/feedback");
    expect(await screen.findByText("Ratings and categories only: a person's feedback has no text.")).toBeTruthy();
  });
});

describe("all walls for a data steward (W15, WEB-20)", () => {
  const CONSOLE = {
    "GET /api/v1/steward/console/operations": ok({ items: [{ operation: "cypher", summary: "Read-only Cypher query over a copy of the records; the answer shows when the copy was loaded." }], next_cursor: null }),
  };

  it("without an approved window: the switch asks for a second person and nothing is sent", async () => {
    const { calls } = mockApi({
      ...base(ME_STELLA), ...CONSOLE,
      "GET /api/v1/oversight/approvals?kind=all_walls_session": ok({ items: [approval()], next_cursor: null }),
    });
    renderApp("/steward/console");
    fireEvent.click(await screen.findByRole("checkbox", { name: "All walls" }));
    expect(await screen.findByText(/needs a request approved by a compliance officer, a second person/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Request all-walls access" }).getAttribute("href")).toBe("/steward/approvals");
    expect((screen.getByRole("button", { name: "Run" }) as HTMLButtonElement).disabled).toBe(true);
    expect(calls.some((c) => c.url.endsWith("/console/queries"))).toBe(false);
  });

  it("with an approved window: the countdown shows, the approval id is sent and walled rows appear", async () => {
    const { calls } = mockApi({
      ...base(ME_STELLA), ...CONSOLE,
      "GET /api/v1/oversight/approvals?kind=all_walls_session": ok({
        items: [approval({ status: "approved", decided_by: CARL_SUB, valid_until: LATER })], next_cursor: null,
      }),
      "POST /api/v1/steward/console/queries": ok(facts([{ m: "https://ifp.example/id/mandate/MND-EU-002", o: "WALLMARK-MEU002-P4X9" }])),
    });
    renderApp("/steward/console");
    fireEvent.click(await screen.findByRole("checkbox", { name: "All walls" }));
    expect(await screen.findByRole("timer")).toBeTruthy();
    expect(screen.getByRole("timer").textContent).toMatch(/^Time left: 2[45]:\d\d$/);
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("WALLMARK-MEU002-P4X9")).toBeTruthy();
    expect(screen.getByText("MND-EU-002")).toBeTruthy(); // an entity address shown as its opaque id
    const sent = calls.find((c) => c.url.endsWith("/console/queries"));
    expect(sent?.body).toMatchObject({ operation: "cypher", all_walls: true, approval_id: APPROVAL_ID });
    expect(sent?.headers.has("Authorization")).toBe(false);
  });

  it("a query behind no wall sends no approval", async () => {
    const { calls } = mockApi({
      ...base(ME_STELLA), ...CONSOLE,
      "GET /api/v1/oversight/approvals?kind=all_walls_session": ok({ items: [], next_cursor: null }),
      "POST /api/v1/steward/console/queries": ok(facts([{ f: "https://ifp.example/id/fund/FND-GL-0001", n: "Aurora Global Equity Fund" }])),
    });
    renderApp("/steward/console");
    fireEvent.click(await screen.findByRole("button", { name: "Run" }));
    expect(await screen.findByText("Aurora Global Equity Fund")).toBeTruthy();
    expect(calls.find((c) => c.url.endsWith("/console/queries"))?.body).toMatchObject({ all_walls: false, approval_id: null });
  });

  it("the platform's refusal is shown as the panel", async () => {
    mockApi({
      ...base(ME_STELLA), ...CONSOLE,
      "GET /api/v1/oversight/approvals?kind=all_walls_session": ok({ items: [], next_cursor: null }),
      "POST /api/v1/steward/console/queries": fail(422, "query_not_allowed", "Only one read-only SELECT or ASK query is allowed.", "evt_" + "4".repeat(32)),
    });
    renderApp("/steward/console");
    fireEvent.click(await screen.findByRole("button", { name: "Run" }));
    expect(await screen.findByText(/Only one read-only SELECT or ASK query is allowed./)).toBeTruthy();
    expect(screen.getByText("evt_" + "4".repeat(32))).toBeTruthy();
  });

  it("My requests: asks with a reason from the list, shows the status and cancels", async () => {
    let listed = [approval()];
    const { calls } = mockApi({
      ...base(ME_STELLA),
      "GET /api/v1/oversight/approvals": () => ok({ items: listed, next_cursor: null }),
      "POST /api/v1/oversight/approvals": (call) => {
        listed = [approval({ reason_code: (call.body as { reason_code: string }).reason_code })];
        return created(listed[0]);
      },
      [`POST /api/v1/oversight/approvals/${APPROVAL_ID}/cancel`]: () => {
        listed = [approval({ status: "cancelled" })];
        return ok(listed[0]);
      },
    });
    renderApp("/steward/approvals");
    expect(await screen.findByText("A compliance officer must approve each request. An approval lasts 30 minutes.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Request all-walls access" }));
    fireEvent.change(screen.getByLabelText("Reason"), { target: { value: "regulatory_request" } });
    expect(screen.queryByRole("textbox")).toBeNull(); // no free-text field
    fireEvent.click(screen.getByRole("button", { name: "Send the request" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/v1/oversight/approvals")).toBe(true));
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ kind: "all_walls_session", target: {}, reason_code: "regulatory_request" });
    expect(await screen.findByText("Waiting for a second person")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("Cancelled")).toBeTruthy();
  });
});

describe("the oversight area (5.9, W16, WEB-21)", () => {
  const RESTRICTIONS = {
    "GET /api/v1/oversight/restrictions?state=active": ok({
      items: [{ restriction_id: "rst_" + "3".repeat(32), entities: [{ class: "ifp:Issuer", id: "ISS-GL-0042" }], reason_code: "inside_information", added_at: "2026-12-21T10:05:49Z", removed_at: null }],
      next_cursor: null, last_restriction_change_at: "2026-12-21T10:05:49Z",
    }),
  };

  it("adding a restriction only asks: the screen says a second person must approve, with the body of 5.9", async () => {
    const { calls } = mockApi({
      ...base(ME_CARL), ...RESTRICTIONS,
      "POST /api/v1/oversight/restrictions": created(approval({ kind: "restriction_add", requested_by: CARL_SUB })),
    });
    renderApp("/oversight/restrictions");
    expect(await screen.findByText(new RegExp(SECOND_PERSON.replace(/[.;]/g, ".")))).toBeTruthy();
    fireEvent.change(screen.getByLabelText("Id"), { target: { value: "ISS-GL-0042" } });
    fireEvent.click(screen.getByRole("button", { name: "Add an entity" }));
    const ids = screen.getAllByLabelText("Id");
    fireEvent.change(ids[1], { target: { value: "INS-GL-0042" } });
    fireEvent.change(screen.getAllByLabelText("Class")[1], { target: { value: "ifp:Instrument" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask to add" }));
    expect(await screen.findByText(/A second compliance officer must approve it on Approval requests/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      entities: [{ class: "ifp:Issuer", id: "ISS-GL-0042" }, { class: "ifp:Instrument", id: "INS-GL-0042" }],
      reason_code: "inside_information",
    });
  });

  it("lift asks with a reason in the query and the restriction stays listed", async () => {
    const { calls } = mockApi({
      ...base(ME_CARL), ...RESTRICTIONS,
      [`DELETE /api/v1/oversight/restrictions/rst_${"3".repeat(32)}?reason_code=correction`]: created(approval({ kind: "restriction_remove" })),
    });
    renderApp("/oversight/restrictions");
    fireEvent.click(await screen.findByRole("button", { name: "Lift" }));
    fireEvent.click(screen.getByRole("button", { name: "Ask to lift" }));
    expect(await screen.findByText(/stays in force until a second compliance officer approves it/)).toBeTruthy();
    const sent = calls.find((c) => c.method === "DELETE");
    expect(sent?.headers.get("X-CSRFToken") ?? "").toBe(""); // no cookie in the test page; the header name is me.csrf's
    expect(screen.getByText("ifp:Issuer ISS-GL-0042")).toBeTruthy();
  });

  it("no Approve on one's own request; Approve on another person's; the execution in words", async () => {
    const mine = approval({ approval_id: "apr_" + "a".repeat(32), kind: "restriction_add", requested_by: CARL_SUB, target: { entities: [{ class: "ifp:Issuer", id: "ISS-GL-0042" }] } });
    const coras = approval({ approval_id: "apr_" + "b".repeat(32), kind: "restriction_add", requested_by: CORA_SUB, target: { entities: [{ class: "ifp:Issuer", id: "ISS-GL-0007" }] } });
    let items = [mine, coras];
    const { calls } = mockApi({
      ...base(ME_CARL),
      "GET /api/v1/oversight/approvals?limit=200": () => ok({ items, next_cursor: null }),
      [`POST /api/v1/oversight/approvals/${coras.approval_id}/decision`]: () => {
        items = [mine, { ...coras, status: "used" }];
        return ok({ approval: { ...coras, status: "used" }, execution: { state: "done", code: null, restriction_id: "rst_" + "9".repeat(32), audit_ref: "evt_" + "9".repeat(32) } });
      },
    });
    renderApp("/oversight/approvals");
    expect(await screen.findByText(SECOND_PERSON)).toBeTruthy();
    expect(await screen.findAllByRole("button", { name: "Approve" })).toHaveLength(1);
    expect(screen.getAllByRole("button", { name: "Cancel" })).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Done")).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({ decision: "approve" });
  });

  it("a failed execution says what to do", async () => {
    const coras = approval({ approval_id: "apr_" + "b".repeat(32), kind: "restriction_add", requested_by: CORA_SUB });
    mockApi({
      ...base(ME_CARL),
      "GET /api/v1/oversight/approvals?limit=200": ok({ items: [coras], next_cursor: null }),
      [`POST /api/v1/oversight/approvals/${coras.approval_id}/decision`]: ok({ approval: { ...coras, status: "used" }, execution: { state: "failed", code: "registry_api_unavailable", restriction_id: null, audit_ref: null } }),
    });
    renderApp("/oversight/approvals");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Failed: registry_api_unavailable. Make a new request.")).toBeTruthy();
  });

  it("the platform refuses one person deciding alone even when the screen is bypassed (WEB-21)", async () => {
    const mine = approval({ approval_id: "apr_" + "a".repeat(32), kind: "restriction_add", requested_by: "someone-else" });
    mockApi({
      ...base(ME_CARL),
      "GET /api/v1/oversight/approvals?limit=200": ok({ items: [mine], next_cursor: null }),
      [`POST /api/v1/oversight/approvals/${mine.approval_id}/decision`]: fail(403, "same_person", "A second person must decide; you cannot decide your own request."),
    });
    renderApp("/oversight/approvals");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").getAttribute("data-code")).toBe("same_person");
  });

  it("the erasure form posts the body of 5.9 and states what erasure means", async () => {
    const { calls } = mockApi({
      ...base(ME_CARL),
      "GET /api/v1/oversight/approvals?limit=200": ok({ items: [], next_cursor: null }),
      "POST /api/v1/oversight/approvals": created(approval({ kind: "erasure" })),
    });
    renderApp("/oversight/approvals");
    expect(await screen.findByText(/can never be read again. The record that they existed remains./)).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Subject id/), { target: { value: "data_subject:ClientContact/CCT-EU-0001" } });
    fireEvent.click(screen.getByRole("button", { name: "Request erasure" }));
    expect(await screen.findByText("Request sent. A second compliance officer must approve it.")).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")?.body).toEqual({
      kind: "erasure", target: { subject_id: "data_subject:ClientContact/CCT-EU-0001" }, reason_code: "data_subject_request",
    });
  });

  it("403 fresh_sign_in_required leads to a fresh sign-in (W24)", async () => {
    const coras = approval({ approval_id: "apr_" + "b".repeat(32), kind: "restriction_add", requested_by: CORA_SUB });
    mockApi({
      ...base(ME_CARL),
      "GET /api/v1/oversight/approvals?limit=200": ok({ items: [coras], next_cursor: null }),
      [`POST /api/v1/oversight/approvals/${coras.approval_id}/decision`]: fail(403, "fresh_sign_in_required"),
    });
    const assign = vi.spyOn(pageNavigation, "assign").mockImplementation(() => undefined);
    renderApp("/oversight/approvals");
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    fireEvent.click(await screen.findByRole("button", { name: "Sign in again" }));
    expect(assign).toHaveBeenCalledWith("/api/v1/auth/login?fresh=1&next=%2Foversight%2Fapprovals");
  });

  it("the audit look-up shows kind, time, actor and outcome", async () => {
    const ref = "evt_" + "5".repeat(32);
    mockApi({
      ...base(ME_CARL),
      [`GET /api/v1/oversight/audit/${ref}`]: ok({ event_id: ref, event_type: "restriction.added", event_time: "2026-12-21T10:05:49Z", actor: "person:" + CARL_SUB, outcome: "ok", reason_code: null }),
    });
    renderApp("/oversight/audit");
    fireEvent.change(await screen.findByLabelText("Reference (evt_...)"), { target: { value: ref } });
    fireEvent.click(screen.getByRole("button", { name: "Look up" }));
    expect(await screen.findByText("restriction.added")).toBeTruthy();
    expect(screen.getByText("2026-12-21 10:05:49 UTC")).toBeTruthy();
  });

  it("an area opened by its address by a person without the role shows the refusal panel and no data (W28)", async () => {
    mockApi({ ...base(ME_EU), "GET /api/v1/oversight/approvals?limit=200": fail(403, "not_entitled", "Your role does not allow this area.", "evt_" + "6".repeat(32)) });
    renderApp("/oversight/approvals");
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByRole("alert").getAttribute("data-code")).toBe("not_entitled");
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByRole("link", { name: "Oversight" })).toBeNull();
  });
});

describe("the console when the list offers cypher (W18, branch 46)", () => {
  const CYPHER_LIST = {
    "GET /api/v1/steward/console/operations": ok({
      items: [{ operation: "cypher", summary: "Read-only Cypher query over a copy of the records; the answer shows when the copy was loaded." }],
      next_cursor: null,
    }),
  };
  const cypherAnswer = (rows: Record<string, string>[], allWalls = false) => ({
    ...facts(rows), all_walls: allWalls, copy_loaded_at: "2026-12-25T09:14:02Z",
  });

  it("labels the text box with the summary, sends cypher and shows the load time and the note", async () => {
    const { calls } = mockApi({
      ...base(ME_STELLA), ...CYPHER_LIST,
      "GET /api/v1/oversight/approvals?kind=all_walls_session": ok({ items: [], next_cursor: null }),
      "POST /api/v1/steward/console/queries": ok(cypherAnswer([{ fund: "FND-GL-0001", name: "Aurora Global Equity Fund" }])),
    });
    renderApp("/steward/console");
    expect(await screen.findByText(/Read-only Cypher query over a copy of the records/)).toBeTruthy();
    await waitFor(() => expect((screen.getByLabelText("Query") as HTMLTextAreaElement).value).toMatch(/^MATCH \(f:Fund\)/));
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("Aurora Global Equity Fund")).toBeTruthy();
    expect(screen.getByText("Copy of the records loaded at 2026-12-25 09:14:02, UTC")).toBeTruthy();
    expect(screen.getByText("Rows about restricted entities are not shown.")).toBeTruthy();
    const sent = calls.find((c) => c.url.endsWith("/console/queries"));
    expect(sent?.body).toMatchObject({ operation: "cypher", all_walls: false, approval_id: null });
  });

  it("an all-walls answer shows the load time without the note", async () => {
    mockApi({
      ...base(ME_STELLA), ...CYPHER_LIST,
      "GET /api/v1/oversight/approvals?kind=all_walls_session": ok({
        items: [approval({ status: "approved", decided_by: CARL_SUB, valid_until: LATER })], next_cursor: null,
      }),
      "POST /api/v1/steward/console/queries": ok(cypherAnswer([{ m: "MND-EU-002", o: "WALLMARK-MEU002-P4X9" }], true)),
    });
    renderApp("/steward/console");
    fireEvent.click(await screen.findByRole("checkbox", { name: "All walls" }));
    await screen.findByRole("timer");
    fireEvent.click(screen.getByRole("button", { name: "Run" }));
    expect(await screen.findByText("WALLMARK-MEU002-P4X9")).toBeTruthy();
    expect(screen.getByText("Copy of the records loaded at 2026-12-25 09:14:02, UTC")).toBeTruthy();
    expect(screen.queryByText("Rows about restricted entities are not shown.")).toBeNull();
  });
});
