// The Mantine theme of the portal (branch 38): Inter (bundled with the page, never fetched from
// elsewhere), one blue for actions, one colour per agent, and the colours of palette.ts as CSS
// variables for light and dark. The colour scheme follows the person's system until they switch
// it; the choice is kept in memory only (web.md 4.2: nothing in the browser's storage), so a
// reload follows the system again.

import {
  createTheme,
  type CSSVariablesResolver,
  type MantineColorScheme,
  type MantineColorSchemeManager,
} from "@mantine/core";
import {
  ACTION_BLUE,
  AGENT_IDS,
  AGENT_SHADES,
  agentTokens,
  NODE_KINDS,
  NODE_LOOKS,
  SURFACES,
  type Scheme,
} from "./palette";

const FONT = "Inter, system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif";

export const theme = createTheme({
  fontFamily: FONT,
  headings: { fontFamily: FONT, fontWeight: "700" },
  primaryColor: "blue",
  primaryShade: { light: 8, dark: 8 },
  colors: { blue: ACTION_BLUE, ...AGENT_SHADES },
  defaultRadius: "md",
  cursorType: "pointer",
  black: SURFACES.light.text,
  focusRing: "auto",
});

function schemeVariables(scheme: Scheme): Record<string, string> {
  const s = SURFACES[scheme];
  const v: Record<string, string> = {
    "--mantine-color-text": s.text,
    "--mantine-color-body": s.card,
    "--mantine-color-dimmed": s.dimmed,
    "--mantine-color-placeholder": s.placeholder,
    "--mantine-color-error": s.error,
    "--mantine-color-anchor": s.link,
    "--mantine-color-default-border": scheme === "light" ? "#ced4da" : "#4a4a4a",
    "--ifp-page": s.page,
    "--ifp-card": s.card,
    "--ifp-raised": s.raised,
    "--ifp-border": s.border,
    "--ifp-text": s.text,
    "--ifp-dimmed": s.dimmed,
    "--ifp-link": s.link,
    "--ifp-action": s.action,
    "--ifp-action-ink": s.actionInk,
    "--ifp-action-soft": s.actionSoft,
    "--ifp-banner-bg": s.bannerBg,
    "--ifp-banner-text": s.bannerText,
    "--ifp-ok-text": s.okText,
    "--ifp-ok-bg": s.okBg,
    "--ifp-warn-text": s.warnText,
    "--ifp-warn-bg": s.warnBg,
    "--ifp-danger-text": s.dangerText,
    "--ifp-danger-bg": s.dangerBg,
    "--ifp-danger-border": s.dangerBorder,
    "--ifp-graph-link": scheme === "light" ? "#868e96" : "#8a8a8a",
    "--ifp-graph-dots": scheme === "light" ? "#dee2e6" : "#3b3b3b",
  };
  for (const agent of AGENT_IDS) {
    const t = agentTokens(agent, scheme);
    v[`--ifp-agent-${agent}-accent`] = t.accent;
    v[`--ifp-agent-${agent}-soft`] = t.soft;
    v[`--ifp-agent-${agent}-line`] = t.line;
    v[`--ifp-agent-${agent}-ink`] = t.ink;
  }
  for (const kind of NODE_KINDS) {
    v[`--ifp-node-${kind}-colour`] = NODE_LOOKS[kind].colour[scheme];
    v[`--ifp-node-${kind}-fill`] = NODE_LOOKS[kind].fill[scheme];
  }
  return v;
}

export const cssVariablesResolver: CSSVariablesResolver = () => ({
  variables: {},
  light: schemeVariables("light"),
  dark: schemeVariables("dark"),
});

/**
 * The person's choice of light or dark, in memory only. `get` gives the default ("auto": the
 * system's) until the person switches; nothing is written to any browser storage.
 */
export function memoryColorSchemeManager(): MantineColorSchemeManager {
  let chosen: MantineColorScheme | null = null;
  return {
    get: (defaultValue) => chosen ?? defaultValue,
    set: (value) => {
      chosen = value;
    },
    subscribe: () => {},
    unsubscribe: () => {},
    clear: () => {
      chosen = null;
    },
  };
}
