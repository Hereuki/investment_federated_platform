// The rule of the Graph tab (web.md 5.4), fixed in the browser because it is computed from the
// facts: one node per distinct `subject.id` of a cited fact (label `subject.label`, colour by
// `subject.class`); for each entry of a cited fact's `values` whose value is a string that equals
// another node's id, or is shaped like an id, a node for that id and a link from the subject,
// labelled with the column name. A fact of a total (subject id null) draws nothing.
// Branch 38: the kind of each node (its colour and shape), and what the details panel says.

import type { Citation, EvidenceItem } from "../api/content";
import { kindOf, type NodeKind } from "../theme/palette";

export const ID_SHAPE = /^[A-Z]{2,4}(-[A-Z0-9]+)+$/;

export interface GraphNode {
  id: string;
  label: string;
  cls: string | null;
}

export interface GraphLink {
  from: string;
  to: string;
  label: string;
}

export interface Graph {
  nodes: GraphNode[];
  links: GraphLink[];
}

export function graphOf(evidence: EvidenceItem[], citations: Citation[]): Graph {
  const cited = new Set(citations.map((c) => c.fact_id));
  const facts = evidence.flatMap((item) => item.envelope.facts).filter((f) => cited.has(f.fact_id));
  const nodes = new Map<string, GraphNode>();
  for (const f of facts) {
    const id = f.subject.id;
    if (id && !nodes.has(id)) nodes.set(id, { id, label: f.subject.label || id, cls: f.subject.class });
  }
  const subjects = new Set(nodes.keys());
  const links = new Map<string, GraphLink>();
  for (const f of facts) {
    const from = f.subject.id;
    if (!from) continue;
    for (const [column, value] of Object.entries(f.values)) {
      if (typeof value !== "string" || value === from) continue;
      if (!subjects.has(value) && !ID_SHAPE.test(value)) continue;
      if (!nodes.has(value)) nodes.set(value, { id: value, label: value, cls: null });
      links.set(`${from}\u0000${value}\u0000${column}`, { from, to: value, label: column });
    }
  }
  return { nodes: [...nodes.values()], links: [...links.values()] };
}

// ---------------------------------------------------------------------------------------------
// Branch 38: colour and shape by kind of node (palette.ts, NODE_LOOKS). A subject's kind comes from
// its ontology class; a node that is only a value (no class) gets the kind its id names by its
// prefix in the demo world's ids (FND-..., ISS-...), or "other".
// ---------------------------------------------------------------------------------------------

const PREFIX_KINDS: Record<string, NodeKind> = {
  MND: "mandate",
  MDT: "mandate",
  PRT: "portfolio",
  FND: "fund",
  HLD: "holding",
  INS: "instrument",
  VEN: "instrument",
  ISS: "issuer",
  SEC: "issuer",
  FAC: "factor",
  FEX: "factor",
  BMK: "benchmark",
  MAC: "benchmark",
  CLI: "client",
  CCT: "client",
  PER: "person",
  REG: "regulation",
  JUR: "regulation",
  ESG: "esg",
  EST: "esg",
  DEAL: "event",
};

export function nodeKind(node: GraphNode): NodeKind {
  if (node.cls) return kindOf(node.cls);
  const prefix = /^([A-Z]{2,4})-/.exec(node.id)?.[1] ?? "";
  return PREFIX_KINDS[prefix] ?? "other";
}

/** The agent best placed to say more about a kind of node (role_agents.yaml's agents). */
export const KIND_AGENTS: Record<NodeKind, string | null> = {
  mandate: "client",
  portfolio: "risk",
  fund: "ops",
  holding: "risk",
  instrument: "trading",
  issuer: "research",
  factor: "risk",
  benchmark: "risk",
  client: "client",
  person: "research",
  regulation: "client",
  esg: "research",
  event: "research",
  other: null,
};

export interface NodeDetails {
  /** The markers of the cited facts that name the node (as subject or as a value). */
  markers: number[];
  /** The first of those facts: "Show in Facts" opens the Facts tab at it. */
  firstFactId: string | null;
  sources: string[];
  linksOut: GraphLink[];
  linksIn: GraphLink[];
}

export function nodeDetails(graph: Graph, evidence: EvidenceItem[], citations: Citation[], id: string): NodeDetails {
  const facts = new Map(evidence.flatMap((item) => item.envelope.facts).map((f) => [f.fact_id, f]));
  const markers: number[] = [];
  const sources = new Set<string>();
  let firstFactId: string | null = null;
  for (const c of [...citations].sort((a, b) => a.marker - b.marker)) {
    const f = facts.get(c.fact_id);
    if (!f) continue;
    const names = f.subject.id === id || Object.values(f.values).some((v) => v === id);
    if (!names) continue;
    if (!markers.includes(c.marker)) markers.push(c.marker);
    firstFactId ??= f.fact_id;
    if (f.provenance.data_product) sources.add(f.provenance.data_product);
  }
  return {
    markers,
    firstFactId,
    sources: [...sources],
    linksOut: graph.links.filter((l) => l.from === id),
    linksIn: graph.links.filter((l) => l.to === id),
  };
}

/** A node: the kind's name on a first line, the label under it. */
export const NODE_HEIGHT = 56;
const MAX_LABEL = 32;
/** The text drawn in a node: a long label is cut (the whole label is in the node's title). */
export const shortLabel = (label: string) => (label.length > MAX_LABEL ? `${label.slice(0, MAX_LABEL - 1)}\u2026` : label);
export const nodeWidth = (label: string) => Math.max(150, Math.round(7.4 * shortLabel(label).length + 32));
