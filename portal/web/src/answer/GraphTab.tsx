// The Graph tab (web.md 5.4): a node-and-link picture of the cited facts, computed in the
// browser from the facts of this answer only; nothing is fetched.
//
// The rule: one node per distinct `subject.id` of a cited fact (label `subject.label`, colour by
// `subject.class`). For each entry of a cited fact's `values` whose value is a string that equals
// another node's id, or is shaped like an id (^[A-Z]{2,4}(-[A-Z0-9]+)+$), a node for that id and
// a link from the subject, labelled with the column name. A fact of a total names no entity
// (subject id null): it draws nothing.
//
// Laid out with elkjs (layered, left to right), loaded when the tab is first opened, and drawn as
// one SVG. Each node carries data-node-id, each link data-from, data-to and data-label; a plain
// list under the picture says the same for a screen reader.

import type { ElkNode } from "elkjs/lib/elk-api";
import { useEffect, useState } from "react";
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

const NODE_HEIGHT = 36;
const MAX_LABEL = 32;
/** The text drawn in a node: a long label is cut (the whole label is in the node's title). */
export const shortLabel = (label: string) => (label.length > MAX_LABEL ? `${label.slice(0, MAX_LABEL - 1)}\u2026` : label);
const nodeWidth = (label: string) => Math.max(80, 7.6 * shortLabel(label).length + 24);

interface Point {
  x: number;
  y: number;
}

interface Placed {
  width: number;
  height: number;
  nodes: (GraphNode & { x: number; y: number; w: number; h: number })[];
  links: (GraphLink & { points: Point[] })[];
}

interface ElkSection {
  startPoint: Point;
  endPoint: Point;
  bendPoints?: Point[];
}

async function place(graph: Graph): Promise<Placed> {
  const { default: ELK } = await import("elkjs/lib/elk.bundled.js");
  const elk = new ELK();
  const input: ElkNode = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.spacing.nodeNode": "24",
      "elk.layered.spacing.nodeNodeBetweenLayers": "80",
      "elk.edgeLabels.placement": "CENTER",
    },
    children: graph.nodes.map((n) => ({ id: n.id, width: nodeWidth(n.label), height: NODE_HEIGHT })),
    edges: graph.links.map((l, i) => ({ id: `link-${i}`, sources: [l.from], targets: [l.to] })),
  };
  const laid = await elk.layout(input);
  const at = new Map((laid.children ?? []).map((c) => [c.id, c]));
  const nodes = graph.nodes.map((n) => {
    const c = at.get(n.id);
    return { ...n, x: c?.x ?? 0, y: c?.y ?? 0, w: c?.width ?? nodeWidth(n.label), h: c?.height ?? NODE_HEIGHT };
  });
  const links = graph.links.map((l, i) => {
    const edge = (laid.edges ?? []).find((e) => e.id === `link-${i}`) as { sections?: ElkSection[] } | undefined;
    const s = edge?.sections?.[0];
    const points = s ? [s.startPoint, ...(s.bendPoints ?? []), s.endPoint] : [];
    return { ...l, points };
  });
  return { width: (laid.width ?? 0) + 16, height: (laid.height ?? 0) + 16, nodes, links };
}

export function GraphTab({ evidence, citations, idPrefix }: { evidence: EvidenceItem[]; citations: Citation[]; idPrefix: string }) {
  // The layout of one graph (by its key); a layout of another graph is not shown.
  const [result, setResult] = useState<{ key: string; placed: Placed | null; failed: boolean } | null>(null);
  const graph = graphOf(evidence, citations);
  const key = JSON.stringify(graph);

  useEffect(() => {
    let live = true;
    const current = JSON.parse(key) as Graph;
    if (current.nodes.length === 0) return undefined;
    place(current).then(
      (p) => live && setResult({ key, placed: p, failed: false }),
      () => live && setResult({ key, placed: null, failed: true }),
    );
    return () => {
      live = false;
    };
  }, [key]);
  const placed = result?.key === key ? result.placed : null;
  const failed = result?.key === key && result.failed;

  if (graph.nodes.length === 0) return <p>None of the cited facts names an entity, so there is nothing to draw.</p>;
  const arrow = `${idPrefix}-arrow`;
  return (
    <div className="graph-tab">
      {failed && <p>The picture could not be drawn. The list below says the same.</p>}
      {!placed && !failed && <p>Drawing the picture...</p>}
      {placed && (
        <svg
          className="graph"
          role="img"
          aria-label={`Picture of the cited facts: ${graph.nodes.length} things and ${graph.links.length} links`}
          width={placed.width}
          height={placed.height}
          viewBox={`-8 -8 ${placed.width} ${placed.height}`}
        >
          <defs>
            <marker id={arrow} viewBox="0 0 10 10" refX="10" refY="5" markerWidth="8" markerHeight="8" orient="auto-start-reverse">
              <path d="M 0 0 L 10 5 L 0 10 z" fill="#555" />
            </marker>
          </defs>
          {placed.links.map((l) => {
            const mid = l.points[Math.floor(l.points.length / 2)] ?? { x: 0, y: 0 };
            const before = l.points[Math.max(0, Math.floor(l.points.length / 2) - 1)] ?? mid;
            return (
              <g key={`${l.from}-${l.to}-${l.label}`} className="graph-link" data-from={l.from} data-to={l.to} data-label={l.label}>
                <polyline
                  points={l.points.map((p) => `${p.x},${p.y}`).join(" ")}
                  fill="none"
                  stroke="#555"
                  markerEnd={`url(#${arrow})`}
                />
                <text x={(mid.x + before.x) / 2} y={(mid.y + before.y) / 2 - 4} textAnchor="middle" className="graph-link-label">
                  {l.label}
                </text>
              </g>
            );
          })}
          {placed.nodes.map((n) => (
            <g key={n.id} className="graph-node" data-node-id={n.id} transform={`translate(${n.x},${n.y})`}>
              <title>{n.cls ? `${n.label} (${n.cls} ${n.id})` : n.id}</title>
              <rect width={n.w} height={n.h} rx="6" fill={colourOf(n.cls)} />
              <text x={n.w / 2} y={n.h / 2 + 4} textAnchor="middle" fill="#fff">
                {shortLabel(n.label)}
              </text>
            </g>
          ))}
        </svg>
      )}
      <ul className="graph-list">
        {graph.links.map((l) => (
          <li key={`${l.from}-${l.to}-${l.label}`}>
            {graph.nodes.find((n) => n.id === l.from)?.label ?? l.from} - {l.label} - {l.to}
          </li>
        ))}
        {graph.nodes
          .filter((n) => !graph.links.some((l) => l.from === n.id || l.to === n.id))
          .map((n) => (
            <li key={n.id}>{n.label}</li>
          ))}
      </ul>
    </div>
  );
}
