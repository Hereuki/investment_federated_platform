// The Graph tab (web.md 5.4): a node-and-link picture of the cited facts, computed in the
// browser from the facts of this answer only; nothing is fetched.
//
// The rule (which nodes and links): graph.ts.
//
// The picture (GraphCanvas.tsx: React Flow, laid out with elkjs) is its own chunk, loaded when the
// tab is first opened. A plain list under it says the same for a screen reader.
//
// Branch 38: a legend of the kinds drawn, and a details panel for the chosen node (its kind, label,
// id, the facts that cite it, its links and sources) with "Show in Facts" and "Ask the <agent>
// about it" (that agent: the one best placed for the node's kind, if the context offers it; the
// question goes into the Ask screen's box in memory only, and is not sent).

import { Badge, Button, NativeSelect, Text, Title } from "@mantine/core";
import { lazy, Suspense, useId, useState, type CSSProperties } from "react";
import type { Citation, Envelope, EvidenceItem } from "../api/content";
import type { Context } from "../api/generated/model";
import { agentLook } from "../theme/agents";
import { NODE_LOOKS, type NodeKind } from "../theme/palette";
import { stoppedText } from "./FactsTab";
import { graphOf, KIND_AGENTS, nodeDetails, nodeKind, type Graph, type GraphNode } from "./graph";

const GraphCanvas = lazy(() => import("./GraphCanvas"));

export interface GraphTabProps {
  evidence: EvidenceItem[];
  citations: Citation[];
  /** The agent that answered (the conversation's), and its context: "Ask the <agent> about it". */
  agent?: string | null;
  context?: Context | null;
  /** "Show in Facts": open the Facts tab at a fact. */
  onShowFact?: (factId: string | null) => void;
  /** "Ask the <agent> about it": open Ask with this agent and question in the box. */
  onAskAbout?: (agent: string, question: string) => void;
}

export const NOTHING_CHOSEN = "Choose a thing in the picture, or in the list above, to see it here.";
export const PICTURE_HINT =
  "Only entities named by the cited facts are drawn. Click a node to see it here; drag to move, scroll to zoom.";

export function askAboutQuestion(label: string): string {
  return `What do you know about ${label}?`;
}

export const DERIVED_NOTE = "Derived: computed at question time from the links of this view.";
export const MODEL_DERIVED_NOTE = "Model-derived: a similarity of graph embeddings; it says where things sit, not why.";

/** Branch 48: the marks the facts of this answer carry, said once above the picture. */
export function GraphMarks({ evidence }: { evidence: EvidenceItem[] }) {
  const facts = evidence.flatMap((item) => item.envelope.facts);
  const derived = facts.some((f) => f.marks.includes("derived"));
  const model = facts.some((f) => f.marks.includes("model-derived"));
  const stopped = evidence
    .map((item) => item.envelope.stopped)
    .filter((s): s is NonNullable<Envelope["stopped"]> => s !== null);
  if (!derived && !model && stopped.length === 0) return null;
  return (
    <ul className="graph-marks" aria-label="Marks of this picture">
      {derived && <li className="mark derived">{DERIVED_NOTE}</li>}
      {model && <li className="mark model-derived">{MODEL_DERIVED_NOTE}</li>}
      {stopped.map((s, i) => (
        <li key={i} className="mark stopped">
          Not complete: {stoppedText(s)}.
        </li>
      ))}
    </ul>
  );
}

function kindStyle(kind: NodeKind): CSSProperties {
  return {
    "--node-colour": `var(--ifp-node-${kind}-colour)`,
    "--node-fill": `var(--ifp-node-${kind}-fill)`,
  } as CSSProperties;
}

/** The kinds drawn in this picture, each with its colour and shape. */
export function Legend({ graph }: { graph: Graph }) {
  const kinds = [...new Set(graph.nodes.map(nodeKind))];
  const titleId = useId();
  return (
    <div className="graph-legend">
      <span className="graph-legend-title" id={titleId}>
        Legend
      </span>
      <ul aria-labelledby={titleId}>
        {kinds.map((kind) => (
          <li key={kind} data-kind={kind} style={kindStyle(kind)}>
            <span className="graph-swatch" data-shape={NODE_LOOKS[kind].shape} aria-hidden="true" />
            {NODE_LOOKS[kind].label}
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Which agent "Ask the <agent> about it" offers for a node, from the context's agents. */
export function askAgentFor(
  node: GraphNode,
  context: Context | null | undefined,
  answering: string | null | undefined,
): { agent: string; name: string } | null {
  if (!context) return null;
  const offered = (id: string | null | undefined) => (id ? context.agents.find((a) => a.agent === id) : undefined);
  const best = offered(KIND_AGENTS[nodeKind(node)]) ?? offered(answering);
  return best ? { agent: best.agent, name: best.display_name } : null;
}

function Details({
  graph,
  node,
  props,
}: {
  graph: Graph;
  node: GraphNode;
  props: GraphTabProps;
}) {
  const kind = nodeKind(node);
  const details = nodeDetails(graph, props.evidence, props.citations, node.id);
  const ask = askAgentFor(node, props.context, props.agent);
  const label = (id: string) => graph.nodes.find((n) => n.id === id)?.label ?? id;
  return (
    <div className="graph-details-body" style={kindStyle(kind)}>
      <Badge variant="light" color="gray" radius="sm" className="graph-kind-badge">
        {NODE_LOOKS[kind].label}
      </Badge>
      <Title order={3} className="graph-details-title">
        {node.label}
      </Title>
      <dl className="graph-facts">
        <div className="graph-fact-row">
          <dt>Id</dt>
          <dd>
            <code>{node.id}</code>
          </dd>
        </div>
        <div className="graph-fact-row">
          <dt>Cited in fact</dt>
          <dd>{details.markers.length > 0 ? details.markers.join(", ") : "-"}</dd>
        </div>
        {details.linksOut.map((l) => (
          <div key={`out-${l.to}-${l.label}`} className="graph-fact-row">
            <dt>{l.label}</dt>
            <dd>{label(l.to)}</dd>
          </div>
        ))}
        {details.linksIn.map((l) => (
          <div key={`in-${l.from}-${l.label}`} className="graph-fact-row">
            <dt>{l.label} of</dt>
            <dd>{label(l.from)}</dd>
          </div>
        ))}
        <div className="graph-fact-row">
          <dt>Source</dt>
          <dd>{details.sources.length > 0 ? details.sources.join(", ") : "-"}</dd>
        </div>
      </dl>
      <div className="graph-details-actions">
        {props.onShowFact && (
          <Button variant="default" fullWidth onClick={() => props.onShowFact?.(details.firstFactId)}>
            Show in Facts
          </Button>
        )}
        {props.onAskAbout && ask && (
          <Button
            fullWidth
            color={agentLook(ask.agent).colour}
            onClick={() => props.onAskAbout?.(ask.agent, askAboutQuestion(node.label))}
          >
            Ask the {ask.name} about it
          </Button>
        )}
      </div>
    </div>
  );
}

export function GraphTab(props: GraphTabProps) {
  const { evidence, citations } = props;
  const graph = graphOf(evidence, citations);
  const [selected, setSelected] = useState<string | null>(null);
  if (graph.nodes.length === 0) {
    return (
      <Text c="dimmed" className="empty-note">
        None of the cited facts names an entity, so there is nothing to draw.
      </Text>
    );
  }
  const node = graph.nodes.find((n) => n.id === selected) ?? null;
  return (
    <div className="graph-tab">
      <GraphMarks evidence={evidence} />
      <Legend graph={graph} />
      <div className="graph-area">
        <div className="graph-canvas">
          <Suspense fallback={<p className="graph-wait">Drawing the picture...</p>}>
            <GraphCanvas graph={graph} selected={selected} onSelect={setSelected} />
          </Suspense>
        </div>
        <aside className="graph-details" aria-label="Selected node">
          <NativeSelect
            label="Thing shown here"
            size="xs"
            value={selected ?? ""}
            data={[{ value: "", label: "None chosen" }, ...graph.nodes.map((n) => ({ value: n.id, label: n.label }))]}
            onChange={(e) => setSelected(e.currentTarget.value || null)}
          />
          {node ? (
            <Details graph={graph} node={node} props={props} />
          ) : (
            <Text size="sm" c="dimmed">
              {NOTHING_CHOSEN}
            </Text>
          )}
          <Text size="xs" c="dimmed">
            {PICTURE_HINT}
          </Text>
        </aside>
      </div>
      <ul className="graph-list" aria-label="The picture as a list">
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
