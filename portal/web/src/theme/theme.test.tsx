// The theme of branch 38: every text colour on its background has a contrast of at least 4.5:1,
// in light and in dark; the light/dark switch works and keeps nothing in the browser.

import { fireEvent, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { browserStorage, mockApi, ok, renderApp } from "../test/fakes";
import { CONTEXTS, ME_EU } from "../test/fixtures";
import { agentLook } from "./agents";
import {
  ACTION_BLUE,
  AGENT_IDS,
  agentTokens,
  contrast,
  NODE_KINDS,
  NODE_LOOKS,
  shadesOf,
  SURFACES,
  type Scheme,
} from "./palette";
import { memoryColorSchemeManager } from "./theme";

const SCHEMES: Scheme[] = ["light", "dark"];
const AA = 4.5;

/** Mantine's darken (rgb times 1 - amount), for its "light" variant in dark. */
function darken(hex: string, amount: number): string {
  const v = [1, 3, 5].map((i) => Math.round(parseInt(hex.slice(i, i + 2), 16) * (1 - amount)));
  return `#${v.map((x) => x.toString(16).padStart(2, "0")).join("")}`;
}

function pairs(scheme: Scheme): [string, string, string][] {
  const s = SURFACES[scheme];
  const out: [string, string, string][] = [];
  for (const [bgName, bg] of [["page", s.page], ["card", s.card], ["raised", s.raised]] as const) {
    out.push([`text on ${bgName}`, s.text, bg]);
    out.push([`secondary text on ${bgName}`, s.dimmed, bg]);
    out.push([`link on ${bgName}`, s.link, bg]);
    out.push([`error on ${bgName}`, s.error, bg]);
    out.push([`placeholder on ${bgName}`, s.placeholder, bg]);
  }
  out.push(["white on the action blue", "#ffffff", s.action]);
  out.push(["selected menu entry, cell badge", s.actionInk, s.actionSoft]);
  out.push(["demo banner", s.bannerText, s.bannerBg]);
  out.push(["Evidence verified", s.okText, s.card]);
  out.push(["ok label", s.okText, s.okBg]);
  out.push(["warning", s.warnText, s.warnBg]);
  out.push(["refusal notice", s.dangerText, s.dangerBg]);
  out.push(["sign-in page note", s.signinText, s.signinBg]);
  for (const agent of AGENT_IDS) {
    const t = agentTokens(agent, scheme);
    out.push([`${agent}: white on the accent`, "#ffffff", t.accent]);
    out.push([`${agent}: ink on its pale background`, t.ink, t.soft]);
    out.push([`${agent}: ink on a card`, t.ink, s.card]);
    out.push([`${agent}: text on its pale background`, s.text, t.soft]);
    out.push([`${agent}: secondary text on its pale background`, s.dimmed, t.soft]);
    // Mantine's "light" variant (badges, the light buttons): shade 9 on shade 1, or shade 0 on
    // shade 9 darkened by half.
    const shades = shadesOf(agent);
    out.push(
      scheme === "light"
        ? [`${agent}: Mantine light variant`, shades[9], shades[1]]
        : [`${agent}: Mantine light variant`, shades[0], darken(shades[9], 0.5)],
    );
  }
  for (const kind of NODE_KINDS) {
    const l = NODE_LOOKS[kind];
    out.push([`graph node ${kind}: kind name`, l.colour[scheme], l.fill[scheme]]);
    out.push([`graph node ${kind}: label`, s.text, l.fill[scheme]]);
  }
  return out;
}

describe("contrast of the theme's colours (WCAG 2.1 AA, 4.5:1)", () => {
  it.each(SCHEMES)("every text and background pair passes in %s", (scheme) => {
    const failing = pairs(scheme)
      .map(([what, fg, bg]) => ({ what, fg, bg, ratio: Math.round(contrast(fg, bg) * 100) / 100 }))
      .filter((p) => p.ratio < AA);
    expect(failing).toEqual([]);
  });

  it("uses the colours of the mock-ups", () => {
    expect(ACTION_BLUE[8]).toBe("#1971c2");
    expect(agentTokens("risk", "light").accent).toBe("#c2410c");
    expect(agentTokens("research", "light").accent).toBe("#6741d9");
    expect(agentTokens("client", "light").accent).toBe("#364fc7");
    expect(agentTokens("trading", "light").accent).toBe("#0b7285");
    expect(agentTokens("ops", "light").accent).toBe("#2b7a3b");
    expect(agentTokens("automatic", "light").accent).toBe("#1971c2");
    expect(SURFACES.light.text).toBe("#212529");
    expect(SURFACES.light.dimmed).toBe("#495057");
  });

  it("gives an agent id it does not know the look of Automatic", () => {
    expect(agentLook("risk").id).toBe("risk");
    expect(agentLook("risk").colour).toBe("risk");
    expect(agentLook("automatic").colour).toBe("blue");
    expect(agentLook("compliance").id).toBe("automatic");
    expect(agentLook(null).id).toBe("automatic");
  });
});

describe("light and dark", () => {
  it("keeps the choice in memory only", () => {
    const manager = memoryColorSchemeManager();
    expect(manager.get("auto")).toBe("auto");
    manager.set("dark");
    expect(manager.get("auto")).toBe("dark");
    manager.clear();
    expect(manager.get("light")).toBe("light");
  });

  it("switches the whole page between light and dark from the frame, and stores nothing", async () => {
    mockApi({ "GET /api/v1/me": ok(ME_EU), "GET /api/v1/contexts": ok(CONTEXTS) });
    renderApp("/help");
    const toDark = await screen.findByRole("button", { name: "Use the dark look" });
    await waitFor(() => expect(document.documentElement.getAttribute("data-mantine-color-scheme")).toBe("light"));
    fireEvent.click(toDark);
    await waitFor(() => expect(document.documentElement.getAttribute("data-mantine-color-scheme")).toBe("dark"));
    fireEvent.click(screen.getByRole("button", { name: "Use the light look" }));
    await waitFor(() => expect(document.documentElement.getAttribute("data-mantine-color-scheme")).toBe("light"));
    expect(browserStorage()).toEqual({ local: 0, session: 0 });
    expect(document.cookie).toBe("");
  });
});
