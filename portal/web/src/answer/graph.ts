// The rule of the Graph tab (web.md 5.4), fixed in the browser because it is computed from the
// facts: one node per distinct `subject.id` of a cited fact (label `subject.label`, colour by
// `subject.class`); for each entry of a cited fact's `values` whose value is a string that equals
// another node's id, or is shaped like an id, a node for that id and a link from the subject,
// labelled with the column name. A fact of a total (subject id null) draws nothing.

import type { Citation, EvidenceItem } from "../api/content";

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

const COLOURS = ["#1f4e79", "#2e7d32", "#8e24aa", "#c62828", "#ef6c00", "#00838f", "#5d4037", "#3949ab"];

/** A colour per ontology class, the same for the same class in every answer. */
export function colourOf(cls: string | null): string {
  if (!cls) return "#6b7280";
  let h = 0;
  for (const ch of cls) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return COLOURS[h % COLOURS.length];
}

export const NODE_HEIGHT = 36;
const MAX_LABEL = 32;
/** The text drawn in a node: a long label is cut (the whole label is in the node's title). */
export const shortLabel = (label: string) => (label.length > MAX_LABEL ? `${label.slice(0, MAX_LABEL - 1)}\u2026` : label);
export const nodeWidth = (label: string) => Math.max(80, 7.6 * shortLabel(label).length + 24);
