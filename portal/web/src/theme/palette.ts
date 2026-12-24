// The colours of the portal (branch 38, the approved mock-ups): one blue for actions, one colour
// per agent, and the few colours of the frame, each for light and dark. Every pair of text and
// background named here is checked for a contrast of at least 4.5:1 (theme.test.ts); the CSS
// variables of the theme (theme.ts) are made from these values, so the check and the page use
// the same numbers.

import type { MantineColorsTuple } from "@mantine/core";

export type Scheme = "light" | "dark";

/** The agents of the platform (policy/role_agents.yaml) and "Automatic". */
export const AGENT_IDS = ["automatic", "risk", "research", "client", "trading", "ops"] as const;
export type AgentId = (typeof AGENT_IDS)[number];

// Ten shades per colour, Mantine's form. Shade 8 is the colour of a filled control (the theme's
// primaryShade is 8 in both schemes), shade 9 the text on a pale background.
export const ACTION_BLUE: MantineColorsTuple = [
  "#e7f5ff", "#d0ebff", "#a5d8ff", "#74c0fc", "#4dabf7", "#339af0", "#228be6", "#1c7ed6", "#1971c2", "#1864ab",
];

export const AGENT_SHADES: Record<Exclude<AgentId, "automatic">, MantineColorsTuple> = {
  risk: ["#fff4e6", "#ffe8cc", "#ffd8a8", "#ffc078", "#ffa94d", "#ff922b", "#fd7e14", "#e8590c", "#c2410c", "#a63d00"],
  research: ["#f3f0ff", "#e5dbff", "#d0bfff", "#b197fc", "#9775fa", "#845ef7", "#7950f2", "#7048e8", "#6741d9", "#5f3dc4"],
  client: ["#edf2ff", "#dbe4ff", "#bac8ff", "#91a7ff", "#748ffc", "#5c7cfa", "#4c6ef5", "#4263eb", "#364fc7", "#2f44ad"],
  trading: ["#e3fafc", "#c5f6fa", "#99e9f2", "#66d9e8", "#3bc9db", "#22b8cf", "#15aabf", "#1098ad", "#0b7285", "#095c6b"],
  ops: ["#ebfbee", "#d3f9d8", "#b2f2bb", "#8ce99a", "#69db7c", "#51cf66", "#40c057", "#37b24d", "#2b7a3b", "#2b6c33"],
};

export function shadesOf(agent: AgentId): MantineColorsTuple {
  return agent === "automatic" ? ACTION_BLUE : AGENT_SHADES[agent];
}

/** The Mantine colour name of an agent's look ("blue" for Automatic, the action blue). */
export function colourName(agent: AgentId): string {
  return agent === "automatic" ? "blue" : agent;
}

// ---------------------------------------------------------------------------------------------
// The frame: page, card, text
// ---------------------------------------------------------------------------------------------

export interface Surface {
  page: string;
  card: string;
  /** A slightly raised band inside a card (table heads, footers). */
  raised: string;
  border: string;
  text: string;
  dimmed: string;
  link: string;
  placeholder: string;
  error: string;
  /** The action blue of a filled button, with white text. */
  action: string;
  /** The text of a selected menu entry, a cell badge or a selected tab, on `actionSoft`. */
  actionInk: string;
  actionSoft: string;
  bannerBg: string;
  bannerText: string;
  okText: string;
  okBg: string;
  warnText: string;
  warnBg: string;
  dangerText: string;
  dangerBg: string;
  dangerBorder: string;
  /** The navy of the sign-in service's page (Keycloak theme), light text on it. */
  signinBg: string;
  signinText: string;
}

export const SURFACES: Record<Scheme, Surface> = {
  light: {
    page: "#f8f9fa",
    card: "#ffffff",
    raised: "#f8f9fa",
    border: "#dee2e6",
    text: "#212529",
    dimmed: "#495057",
    link: "#1864ab",
    placeholder: "#687078",
    error: "#c92a2a",
    action: "#1971c2",
    actionInk: "#1864ab",
    actionSoft: "#e7f5ff",
    bannerBg: "#fff3bf",
    bannerText: "#5c3c00",
    okText: "#2b6c33",
    okBg: "#ebfbee",
    warnText: "#7a2e00",
    warnBg: "#fff4e6",
    dangerText: "#7a2e00",
    dangerBg: "#fff4e6",
    dangerBorder: "#ffd8a8",
    signinBg: "#0f2a4a",
    signinText: "#c5d6ea",
  },
  dark: {
    page: "#1a1a1a",
    card: "#242424",
    raised: "#2b2b2b",
    border: "#3b3b3b",
    text: "#dcdcdc",
    dimmed: "#b8b8b8",
    link: "#74c0fc",
    placeholder: "#a3a3a3",
    error: "#ffa8a8",
    action: "#1971c2",
    actionInk: "#a5d8ff",
    actionSoft: "#1b3049",
    bannerBg: "#3d3410",
    bannerText: "#ffec99",
    okText: "#8ce99a",
    okBg: "#1c3322",
    warnText: "#ffc078",
    warnBg: "#3a2614",
    dangerText: "#ffc078",
    dangerBg: "#3a2614",
    dangerBorder: "#7a3a12",
    signinBg: "#0f2a4a",
    signinText: "#c5d6ea",
  },
};

// ---------------------------------------------------------------------------------------------
// One look per agent
// ---------------------------------------------------------------------------------------------

export interface AgentTokens {
  /** The colour of the agent's icon tile and its Send button (white text and icon on it). */
  accent: string;
  /** The pale background of the agent's card and of a chosen entry in the list. */
  soft: string;
  line: string;
  /** Text in the agent's colour, on `soft` or on a card. */
  ink: string;
}

/** `a` over `b` with the weight `w` of `a` (0..1), both "#rrggbb". */
export function mix(a: string, b: string, w: number): string {
  const pa = rgb(a);
  const pb = rgb(b);
  const out = pa.map((v, i) => Math.round(v * w + pb[i] * (1 - w)));
  return `#${out.map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

export function agentTokens(agent: AgentId, scheme: Scheme): AgentTokens {
  const s = shadesOf(agent);
  if (scheme === "light") return { accent: s[8], soft: s[0], line: s[2], ink: s[9] };
  const card = SURFACES.dark.card;
  return { accent: s[8], soft: mix(s[8], card, 0.2), line: mix(s[8], card, 0.55), ink: s[2] };
}

// ---------------------------------------------------------------------------------------------
// The graph: colour and shape by kind of node (web.md 5.4: colour by subject.class)
// ---------------------------------------------------------------------------------------------

export const NODE_KINDS = [
  "mandate",
  "portfolio",
  "fund",
  "holding",
  "instrument",
  "issuer",
  "factor",
  "benchmark",
  "client",
  "person",
  "regulation",
  "esg",
  "event",
  "other",
] as const;
export type NodeKind = (typeof NODE_KINDS)[number];

export type NodeShape = "box" | "pill" | "dashed";

export interface NodeLook {
  label: string;
  shape: NodeShape;
  /** The border, the legend's swatch and the colour of the kind's name in a node. */
  colour: Record<Scheme, string>;
  /** The node's background. */
  fill: Record<Scheme, string>;
}

const card = (scheme: Scheme) => SURFACES[scheme].card;
const look = (label: string, shape: NodeShape, light: string, dark: string, soft: string | null): NodeLook => ({
  label,
  shape,
  colour: { light, dark },
  fill: { light: soft ?? card("light"), dark: soft ? mix(light, card("dark"), 0.2) : card("dark") },
});

export const NODE_LOOKS: Record<NodeKind, NodeLook> = {
  mandate: look("Mandate", "box", "#364fc7", "#bac8ff", "#edf2ff"),
  portfolio: look("Portfolio", "box", "#364fc7", "#bac8ff", null),
  fund: look("Fund", "box", "#0b7285", "#99e9f2", null),
  holding: look("Holding", "dashed", "#495057", "#c9c9c9", null),
  instrument: look("Instrument", "box", "#495057", "#c9c9c9", null),
  issuer: look("Issuer", "box", "#6741d9", "#d0bfff", null),
  factor: look("Factor", "pill", "#a63d00", "#ffc078", "#fff4e6"),
  benchmark: look("Benchmark or macro", "pill", "#2b6c33", "#8ce99a", "#ebfbee"),
  client: look("Client", "box", "#1864ab", "#a5d8ff", "#e7f5ff"),
  person: look("Person", "pill", "#1864ab", "#a5d8ff", null),
  regulation: look("Rule or place", "box", "#862e9c", "#eebefa", null),
  esg: look("ESG", "pill", "#2b7a3b", "#b2f2bb", null),
  event: look("Event", "dashed", "#a61e4d", "#fcc2d7", null),
  other: look("Other", "dashed", "#495057", "#c9c9c9", null),
};

/** The kind of a node from its ontology class (null: a value that names an id only). */
export function kindOf(cls: string | null): NodeKind {
  switch ((cls ?? "").replace(/^ifp:/, "")) {
    case "Mandate":
    case "MandateRestriction":
      return "mandate";
    case "Portfolio":
      return "portfolio";
    case "Fund":
      return "fund";
    case "Holding":
      return "holding";
    case "Instrument":
    case "Venue":
      return "instrument";
    case "Issuer":
    case "SectorNode":
      return "issuer";
    case "RiskFactor":
    case "FactorExposure":
      return "factor";
    case "Benchmark":
    case "MacroIndicator":
      return "benchmark";
    case "Client":
    case "ClientContact":
      return "client";
    case "Person":
    case "Employee":
      return "person";
    case "Regulation":
    case "Jurisdiction":
      return "regulation";
    case "EsgAssessment":
    case "EsgTopic":
      return "esg";
    case "DealEvent":
    case "Engagement":
      return "event";
    default:
      return "other";
  }
}

// ---------------------------------------------------------------------------------------------
// Contrast (WCAG 2.1, relative luminance)
// ---------------------------------------------------------------------------------------------

function rgb(hex: string): [number, number, number] {
  const m = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex);
  if (!m) throw new Error(`not a colour: ${hex}`);
  return [parseInt(m[1], 16), parseInt(m[2], 16), parseInt(m[3], 16)];
}

export function luminance(hex: string): number {
  const [r, g, b] = rgb(hex).map((v) => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}
