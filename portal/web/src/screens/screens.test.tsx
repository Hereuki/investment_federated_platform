// The screens of the slice, rendered as the whole application against a mocked portal:
// sign-in (5.1, W26), the frame (4.3), the context picker (5.2, W29), Ask (5.3, section 7,
// WB1, WB2) and the guards (W23, section 10).
import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it } from "vitest";
import { browserStorage, created, fail, FakeEventSource, mockApi, ok, renderApp } from "../test/fakes";
import {
  CONTEXTS,
  contextsWith,
  conversation,
  ME_EU,
  ME_SIGNED_OUT,
  ME_US,
  QUESTION,
  SUGGESTIONS,
  TURN_CREATED,
} from "../test/fixtures";
import { SIGN_IN_ERRORS } from "./SignIn";

const SIGNED_IN = {
  "GET /api/v1/me": ok(ME_EU),
  "GET /api/v1/contexts": ok(CONTEXTS),
  "GET /api/v1/contexts/eu-m001/suggestions": ok(SUGGESTIONS),
};

describe("sign-in (5.1)", () => {
  it("shows the cell badge, the sentence and a plain link to the portal's sign-in with next", async () => {
    mockApi({ "GET /api/v1/me": ok(ME_SIGNED_OUT) });
    renderApp("/signin?next=/ask");
    expect(await screen.findByText("You are about to sign in to the EU cell.")).toBeTruthy();
    expect(screen.getByText("EU cell")).toBeTruthy();
    const link = screen.getByRole("link", { name: "Sign in" });
    expect(link.getAttribute("href")).toBe("/api/v1/auth/login?next=%2Fask&lang=en");
    expect(screen.getByText("Demonstration: all data is synthetic")).toBeTruthy();
  });

  it.each(Object.entries(SIGN_IN_ERRORS))("shows the sentence for ?error=%s (W26)", async (code, sentence) => {
    mockApi({ "GET /api/v1/me": ok(ME_SIGNED_OUT) });
    renderApp(`/signin?error=${code}`);
    expect(await screen.findByText(sentence)).toBeTruthy();
  });

  it("does not take next from another site", async () => {
    mockApi({ "GET /api/v1/me": ok(ME_SIGNED_OUT) });
    renderApp("/signin?next=//evil.example/x");
    const link = await screen.findByRole("link", { name: "Sign in" });
    expect(link.getAttribute("href")).toBe("/api/v1/auth/login?next=%2F&lang=en");
  });

  it("sends a person who is not signed in from any route to /signin with the route in next", async () => {
    mockApi({ "GET /api/v1/me": ok(ME_SIGNED_OUT) });
    renderApp("/ask");
    const link = await screen.findByRole("link", { name: "Sign in" });
    expect(link.getAttribute("href")).toBe("/api/v1/auth/login?next=%2Fask&lang=en");
  });

  it("sends a person who is already signed in on to next", async () => {
    mockApi(SIGNED_IN);
    renderApp("/signin?next=/contexts");
    expect(await screen.findByText("Where are you working?")).toBeTruthy();
  });
});

describe("the frame (4.3)", () => {
  it("names the cell, links to the other cell, shows the person and hides areas the person cannot use", async () => {
    mockApi(SIGNED_IN);
    renderApp("/contexts");
    expect(await screen.findByText("Where are you working?")).toBeTruthy();
    expect(screen.getByText("EU cell")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Go to the US cell" }).getAttribute("href")).toBe("http://localhost:8081");
    expect(screen.getByText("Rob Risk")).toBeTruthy();
    expect(screen.getByText("risk-analyst")).toBeTruthy();
    for (const name of ["Ask", "History", "Library", "Help"]) expect(screen.getByRole("link", { name })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Steward" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Oversight" })).toBeNull();
  });

  it("names the US cell on the US portal, with the same files", async () => {
    mockApi({ ...SIGNED_IN, "GET /api/v1/me": ok({ ...ME_US, areas: { steward: true, oversight: true } }) });
    renderApp("/help");
    expect(await screen.findByText("US cell")).toBeTruthy();
    expect(screen.queryByText("EU cell")).toBeNull();
    expect(screen.getByRole("link", { name: "Go to the EU cell" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Steward" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Oversight" })).toBeTruthy();
  });

  it("shows the context band with the last-used context after a reload", async () => {
    mockApi(SIGNED_IN);
    renderApp("/ask");
    const band = await screen.findByLabelText("Working context");
    await waitFor(() => expect(band.textContent).toBe("Mandate M-EU-001 (EU) Mandate - EU cell"));
  });

  it('shows "The portal cannot be reached" with "Try again" when me fails', async () => {
    mockApi({ "GET /api/v1/me": fail(502, "portal_unavailable") });
    renderApp("/ask");
    expect(await screen.findByText("The portal cannot be reached")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });

  it('answers an unknown route with "There is no such page"', async () => {
    mockApi(SIGNED_IN);
    renderApp("/no/such/page");
    expect(await screen.findByText("There is no such page")).toBeTruthy();
  });
});

describe("the context picker (5.2)", () => {
  it("shows one card per context, marks the last used, and on a choice remembers it and opens Ask", async () => {
    const { calls } = mockApi({ ...SIGNED_IN, "PUT /api/v1/contexts/last": ok({ context_id: "eu-public" }) });
    renderApp("/contexts");
    expect(await screen.findByRole("button", { name: /^Mandate M-EU-001 \(EU\)last used/ })).toBeTruthy();
    expect(screen.getAllByText("last used")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: /^Public \(EU\)/ }));
    expect(await screen.findByRole("heading", { name: "Ask" })).toBeTruthy();
    const put = calls.find((c) => c.method === "PUT");
    expect(put?.url).toBe("/api/v1/contexts/last");
    expect(put?.body).toEqual({ context_id: "eu-public" });
    await waitFor(() => expect(screen.getByLabelText("Working context").textContent).toContain("Public (EU)"));
  });

  it("an empty list shows the sentence of 5.2 and the cell switch, and Ask cannot be reached (W29)", async () => {
    mockApi({ ...SIGNED_IN, "GET /api/v1/contexts": ok({ items: [], next_cursor: null }) });
    renderApp("/ask");
    expect(
      await screen.findByText(
        "You have no working context in the EU cell. Your entitlements are managed in the sign-in service.",
      ),
    ).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Ask" })).toBeNull();
  });
});

describe("Ask (5.3, section 7)", () => {
  beforeEach(() => FakeEventSource.install());

  async function openAsk() {
    renderApp("/ask");
    return (await screen.findByRole("textbox", { name: "Your question" })) as HTMLTextAreaElement;
  }

  it("before typing shows the agent chip Automatic, the time chip Latest and the model route line (WEB-08 at L1)", async () => {
    mockApi(SIGNED_IN);
    await openAsk();
    expect((screen.getByRole("combobox", { name: "Agent" }) as HTMLSelectElement).selectedOptions[0].textContent).toBe("Automatic");
    expect((screen.getByRole("combobox", { name: "Time" }) as HTMLSelectElement).selectedOptions[0].textContent).toBe("Latest");
    expect(
      screen.getByText("Your question will be answered by the local model, inside the EU cell. Nothing leaves the cell."),
    ).toBeTruthy();
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("a suggested question fills the box and does not send", async () => {
    const { calls } = mockApi(SIGNED_IN);
    const box = await openAsk();
    fireEvent.click(await screen.findByRole("button", { name: QUESTION }));
    expect(box.value).toBe(QUESTION);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("Enter sends the turn the line announced, then opens the conversation (WB1)", async () => {
    const { calls } = mockApi({
      ...SIGNED_IN,
      "POST /api/v1/turns": created(TURN_CREATED),
      [`GET /api/v1/conversations/${TURN_CREATED.conversation_id}`]: ok(conversation("running")),
    });
    const box = await openAsk();
    fireEvent.change(box, { target: { value: `  ${QUESTION}  ` } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByRole("heading", { name: TURN_CREATED.title })).toBeTruthy();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toBe("/api/v1/turns");
    expect(post?.body).toEqual({
      question: QUESTION,
      context_id: "eu-m001",
      conversation_id: null,
      agent: "automatic",
      time: { mode: "latest" },
      shown_model_routes: ["local"],
      build_if_missing: false,
      cross_region: null,
    });
    // the question is in no address (WB5) and nowhere in the browser's storage (WB3)
    expect(calls.every((c) => !c.url.includes("factor"))).toBe(true);
    expect(browserStorage()).toEqual({ local: 0, session: 0 });
    expect(FakeEventSource.last().url).toBe(TURN_CREATED.events_url);
  });

  it("Shift+Enter does not send", async () => {
    const { calls } = mockApi(SIGNED_IN);
    const box = await openAsk();
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.keyDown(box, { key: "Enter", shiftKey: true });
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("a named agent and a fixed time pair are sent as chosen", async () => {
    const { calls } = mockApi({ ...SIGNED_IN, "POST /api/v1/turns": fail(409, "no_agent_for_context") });
    const box = await openAsk();
    fireEvent.change(screen.getByRole("combobox", { name: "Agent" }), { target: { value: "risk" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Time" }), { target: { value: "fixed" } });
    fireEvent.change(screen.getByLabelText("True as of"), { target: { value: "2026-06-30" } });
    fireEvent.change(screen.getByLabelText("As known on"), { target: { value: "2026-07-15" } });
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("No agent you may use has a view for this context.");
    expect(calls.find((c) => c.method === "POST")?.body).toMatchObject({
      agent: "risk",
      time: { mode: "fixed", as_of: "2026-06-30", known_at: "2026-07-15T23:59:59Z" },
      shown_model_routes: ["local"],
    });
  });

  it("keeps Send disabled for a date in the future", async () => {
    mockApi(SIGNED_IN);
    const box = await openAsk();
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Time" }), { target: { value: "fixed" } });
    fireEvent.change(screen.getByLabelText("True as of"), { target: { value: "2999-01-01" } });
    fireEvent.change(screen.getByLabelText("As known on"), { target: { value: "2999-01-01" } });
    expect(screen.getByText("A date cannot be in the future.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("with no model permitted shows the line, keeps Send disabled and sends nothing (WB2)", async () => {
    const { calls } = mockApi({ ...SIGNED_IN, "GET /api/v1/contexts": ok(contextsWith("none", null)) });
    const box = await openAsk();
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(screen.getByText("No language model is permitted for this data here. A question would be refused.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Send" }) as HTMLButtonElement).disabled).toBe(true);
    expect(calls.some((c) => c.method === "POST")).toBe(false);
  });

  it("on a refusal stays on the screen, keeps the text and shows the panel with its reference", async () => {
    mockApi({ ...SIGNED_IN, "POST /api/v1/turns": fail(403, "policy_denied", "No.", "evt_0123") });
    const box = await openAsk();
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Your role does not allow this agent to be used for this purpose here.")).toBeTruthy();
    expect(screen.getByText("evt_0123")).toBeTruthy();
    expect(box.value).toBe("q");
  });

  it("on model_route_not_shown reads the contexts again and shows the new route", async () => {
    let contextsCalls = 0;
    mockApi({
      ...SIGNED_IN,
      "GET /api/v1/contexts": () => {
        contextsCalls += 1;
        return ok(contextsCalls === 1 ? CONTEXTS : contextsWith("hosted"));
      },
      "POST /api/v1/turns": fail(409, "model_route_not_shown"),
    });
    const box = await openAsk();
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText(/The model that would answer has changed/)).toBeTruthy();
    expect(await screen.findByText(/sent to the hosted model, outside this cell/)).toBeTruthy();
  });

  it("shows a counter from 1800 characters and accepts at most 2000", async () => {
    mockApi(SIGNED_IN);
    const box = await openAsk();
    expect(box.maxLength).toBe(2000);
    fireEvent.change(box, { target: { value: "x".repeat(1799) } });
    expect(screen.queryByText("1799 / 2000")).toBeNull();
    fireEvent.change(box, { target: { value: "x".repeat(1800) } });
    expect(screen.getByText("1800 / 2000")).toBeTruthy();
  });
});

describe("sign-out", () => {
  it("posts the sign-out with the CSRF header, drops the loaded data and shows the sign-in screen", async () => {
    document.cookie = "ifp_eu_csrf=s1; path=/";
    const { calls } = mockApi({
      ...SIGNED_IN,
      "GET /api/v1/me": (_call, n) => ok(n === 1 ? ME_EU : ME_SIGNED_OUT),
      "POST /api/v1/auth/logout": ok({ signed_out: true, redirect_to: "/signin" }),
    });
    renderApp("/contexts");
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeTruthy();
    expect(screen.queryByText("Rob Risk")).toBeNull();
    const post = calls.find((c) => c.method === "POST");
    expect(post?.url).toBe("/api/v1/auth/logout");
    expect(post?.headers.get("X-CSRFToken")).toBe("s1");
  });
});

describe("401 on any call (W23)", () => {
  it("drops the loaded data and opens the sign-in screen with the route in next", async () => {
    // the session ended: me says so from the next read on
    mockApi({
      ...SIGNED_IN,
      "GET /api/v1/me": (_call, n) => ok(n === 1 ? ME_EU : ME_SIGNED_OUT),
      "GET /api/v1/contexts": fail(401, "unauthenticated"),
    });
    renderApp("/contexts");
    const link = await screen.findByRole("link", { name: "Sign in" });
    expect(link.getAttribute("href")).toBe("/api/v1/auth/login?next=%2Fcontexts&lang=en");
    expect(screen.queryByText("Rob Risk")).toBeNull();
  });
});
