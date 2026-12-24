// The Graph tab (web.md 5.4): a node-and-link picture of the cited facts, computed in the
// browser from the facts of this answer only; nothing is fetched.
//
// The rule (which nodes and links): graph.ts.
//
// The picture (GraphCanvas.tsx: React Flow, laid out with elkjs) is its own chunk, loaded when the
// tab is first opened. A plain list under it says the same for a screen reader.

import { lazy, Suspense } from "react";
import type { Citation, EvidenceItem } from "../api/content";
import { graphOf } from "./graph";

const GraphCanvas = lazy(() => import("./GraphCanvas"));

export function GraphTab({ evidence, citations }: { evidence: EvidenceItem[]; citations: Citation[] }) {
  const graph = graphOf(evidence, citations);
  if (graph.nodes.length === 0) return <p>None of the cited facts names an entity, so there is nothing to draw.</p>;
  return (
    <div className="graph-tab">
      <Suspense fallback={<p>Drawing the picture...</p>}>
        <GraphCanvas graph={graph} />
      </Suspense>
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
