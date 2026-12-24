// One look per agent on Ask (branch 38): the person sees only the agents of the chosen context,
// each with its colour and icon; choosing one changes the card, the Send button's colour, the
// suggested questions and the recent conversations, and nothing new is asked of the platform.

import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { ContextList } from "../api/generated/model";
import { mockApi, ok, renderApp } from "../test/fakes";
import { CONTEXTS, ME_EU, SUGGESTIONS, TURN_CREATED } from "../test/fixtures";
import { AGENT_ICON_PATHS } from "../theme/icons";

const RISK = CONTEXTS.items[0].agents[0];
const RESEARCH = CONTEXTS.items[1].agents[0];
/** rob.risk in Mandate M-EU-001: the Risk and the Research agent, as role_agents.yaml gives. */
const TWO_AGENTS: ContextList = {
  items: [{ ...CONTEXTS.items[0], agents: [RISK, { ...RESEARCH, default: false }] }],
  next_cursor: null,
};
const SUMMARY = {
  conversation_id: TURN_CREATED.conversation_id,
  title: "Risk agent - Mandate M-EU-001 (EU) - 21 Dec 2026",
  context_id: "eu-m001",
  agent: "risk",
  time: { mode: "latest" },
  turn_count: 1,
  created_at: "2026-12-21T09:14:40Z",
  last_turn_at: "2026-12-21T09:31:12Z",
  archived: false,
};
const RESEARCH_SUMMARY = {
  ...SUMMARY,
  conversation_id: "cnv_00000000000000000000000000000009",
  title: "Research agent - Mandate M-EU-001 (EU) - 20 Dec 2026",
  agent: "research",
};

function api(contexts: ContextList = TWO_AGENTS) {
  return mockApi({
    "GET /api/v1/me": ok(ME_EU),
    "GET /api/v1/contexts": ok(contexts),
    "GET /api/v1/contexts/eu-m001/suggestions": ok({
      items: [...SUGGESTIONS.items, { id: "research-q1", agent: "research", question: "Who are the peers of the issuer?" }],
      next_cursor: null,
    }),
    "GET /api/v1/conversations?archived=false&context_id=eu-m001": ok({ items: [SUMMARY, RESEARCH_SUMMARY], next_cursor: null }),
  });
}

async function agentList() {
  renderApp("/ask");
  return within(await screen.findByRole("complementary", { name: "Agents" }));
}

function iconPath(element: HTMLElement): string | null {
  return element.querySelector("svg path")?.getAttribute("d") ?? null;
}

describe("one look per agent on Ask (branch 38)", () => {
  it("lists only the agents of the person's context, Automatic first, each with its own icon", async () => {
    const { calls } = api();
    const list = await agentList();
    const options = list.getAllByRole("button");
    expect(options.map((b) => b.querySelector(".agent-option-name")?.textContent)).toEqual([
      "Automatic",
      "Risk agent",
      "Research agent",
    ]);
    expect(options.map((b) => b.getAttribute("data-agent"))).toEqual(["automatic", "risk", "research"]);
    expect(options.map(iconPath)).toEqual([AGENT_ICON_PATHS.automatic, AGENT_ICON_PATHS.risk, AGENT_ICON_PATHS.research]);
    expect(options.map((b) => b.getAttribute("aria-pressed"))).toEqual(["true", "false", "false"]);
    for (const absent of ["Client agent", "Trading agent", "Ops agent"]) expect(list.queryByText(absent)).toBeNull();
    // only the calls of the screen: me, contexts, suggestions, the person's conversations here
    const reads = [...new Set(calls.map((c) => `${c.method} ${c.url}`))].sort();
    expect(reads).toEqual([
      "GET /api/v1/contexts",
      "GET /api/v1/contexts/eu-m001/suggestions",
      "GET /api/v1/conversations?archived=false&context_id=eu-m001",
      "GET /api/v1/me",
    ]);
  });

  it("a person with one agent sees Automatic and that agent only", async () => {
    api(CONTEXTS);
    const list = await agentList();
    expect(list.getAllByRole("button").map((b) => b.getAttribute("data-agent"))).toEqual(["automatic", "risk"]);
  });

  it("choosing an agent gives its card, its colour on Send, its questions and its recent conversations", async () => {
    api();
    const list = await agentList();
    const layout = document.querySelector<HTMLElement>(".ask-layout");
    expect(layout?.getAttribute("data-agent")).toBe("automatic");
    expect(screen.getByRole("heading", { name: "Let the platform choose the agent" })).toBeTruthy();
    // Automatic: every suggestion, every recent conversation of the context
    expect(within(await screen.findByRole("region", { name: "Suggested questions" })).getAllByRole("button")).toHaveLength(3);
    await waitFor(() =>
      expect(within(screen.getByRole("region", { name: "Recent with this agent" })).getAllByRole("link")).toHaveLength(3),
    );

    fireEvent.click(list.getByRole("button", { name: /^Research agent/ }));
    expect(layout?.getAttribute("data-agent")).toBe("research");
    expect(layout?.style.getPropertyValue("--agent-accent")).toBe("var(--ifp-agent-research-accent)");
    expect(list.getByRole("button", { name: /^Research agent/ }).getAttribute("aria-pressed")).toBe("true");
    const card = screen.getByRole("region", { name: "Chosen agent" });
    expect(within(card).getByRole("heading", { name: "Ask the Research agent" })).toBeTruthy();
    expect(within(card).getByText(RESEARCH.description)).toBeTruthy();
    expect(within(card).getByText("ESG scores")).toBeTruthy();
    expect(iconPath(card)).toBe(AGENT_ICON_PATHS.research);
    const send = screen.getByRole("button", { name: "Send" });
    expect(send.getAttribute("style")).toContain("--mantine-color-research");
    // the agent chip follows the list, and the list follows the chip
    expect((screen.getByRole("combobox", { name: "Agent" }) as HTMLSelectElement).value).toBe("research");
    const suggestions = within(screen.getByRole("region", { name: "Suggested questions" })).getAllByRole("button");
    expect(suggestions.map((b) => b.textContent)).toEqual(["Who are the peers of the issuer?"]);
    const recent = within(screen.getByRole("region", { name: "Recent with this agent" }));
    expect(recent.getByRole("link", { name: /^Research agent - Mandate M-EU-001/ })).toBeTruthy();
    expect(recent.queryByRole("link", { name: /^Risk agent/ })).toBeNull();

    fireEvent.change(screen.getByRole("combobox", { name: "Agent" }), { target: { value: "risk" } });
    expect(layout?.getAttribute("data-agent")).toBe("risk");
    expect(screen.getByRole("button", { name: "Send" }).getAttribute("style")).toContain("--mantine-color-risk");
    expect(list.getByRole("button", { name: /^Risk agent/ }).getAttribute("aria-pressed")).toBe("true");
  });

  it("gives an agent id it does not know the look of Automatic, with the name the platform gives", async () => {
    const odd = { ...RISK, agent: "compliance", display_name: "Compliance agent" };
    api({ items: [{ ...CONTEXTS.items[0], agents: [odd] }], next_cursor: null });
    const list = await agentList();
    const option = list.getByRole("button", { name: /^Compliance agent/ });
    expect(option.getAttribute("data-agent")).toBe("automatic");
    expect(iconPath(option)).toBe(AGENT_ICON_PATHS.automatic);
  });
});
