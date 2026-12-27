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
import { messages, useLang, type Lang } from "../i18n";
import { en } from "../i18n/messages/answer";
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

export const NOTHING_CHOSEN = en.graph.nothingChosen;
export const PICTURE_HINT = en.graph.pictureHint;

/** The question "Ask the <agent> about it" puts in the Ask screen's box, in the interface language. */
export function askAboutQuestion(label: string, lang: Lang = "en"): string {
  return messages(lang).answer.graph.askAboutQuestion(label);
}

export const DERIVED_NOTE = en.graph.derivedNote;
export const MODEL_DERIVED_NOTE = en.graph.modelDerivedNote;

/** Branch 48: the marks the facts of this answer carry, said once above the picture. */
export function GraphMarks({ evidence }: { evidence: EvidenceItem[] }) {
  const { lang } = useLang();
  const t = messages(lang).answer.graph;
  const facts = evidence.flatMap((item) => item.envelope.facts);
  const derived = facts.some((f) => f.marks.includes("derived"));
  const model = facts.some((f) => f.marks.includes("model-derived"));
  const stopped = evidence
    .map((item) => item.envelope.stopped)
    .filter((s): s is NonNullable<Envelope["stopped"]> => s !== null);
  if (!derived && !model && stopped.length === 0) return null;
  return (
    <ul className="graph-marks" aria-label={t.marksLabel}>
      {derived && <li className="mark derived">{t.derivedNote}</li>}
      {model && <li className="mark model-derived">{t.modelDerivedNote}</li>}
      {stopped.map((s, i) => (
        <li key={i} className="mark stopped">
          {t.notComplete(stoppedText(s, lang))}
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
  const t = messages(useLang().lang).answer.graph;
  const kinds = [...new Set(graph.nodes.map(nodeKind))];
  const titleId = useId();
  return (
    <div className="graph-legend">
      <span className="graph-legend-title" id={titleId}>
        {t.legend}
      </span>
      <ul aria-labelledby={titleId}>
        {kinds.map((kind) => (
          <li key={kind} data-kind={kind} style={kindStyle(kind)}>
            <span className="graph-swatch" data-shape={NODE_LOOKS[kind].shape} aria-hidden="true" />
            {t.kinds[kind]}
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
  const { lang } = useLang();
  const t = messages(lang).answer.graph;
  const kind = nodeKind(node);
  const details = nodeDetails(graph, props.evidence, props.citations, node.id);
  const ask = askAgentFor(node, props.context, props.agent);
  const label = (id: string) => graph.nodes.find((n) => n.id === id)?.label ?? id;
  return (
    <div className="graph-details-body" style={kindStyle(kind)}>
      <Badge variant="light" color="gray" radius="sm" className="graph-kind-badge">
        {t.kinds[kind]}
      </Badge>
      <Title order={3} className="graph-details-title">
        {node.label}
      </Title>
      <dl className="graph-facts">
        <div className="graph-fact-row">
          <dt>{t.id}</dt>
          <dd>
            <code>{node.id}</code>
          </dd>
        </div>
        <div className="graph-fact-row">
          <dt>{t.citedInFact}</dt>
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
            <dt>{t.linkOf(l.label)}</dt>
            <dd>{label(l.from)}</dd>
          </div>
        ))}
        <div className="graph-fact-row">
          <dt>{t.source}</dt>
          <dd>{details.sources.length > 0 ? details.sources.join(", ") : "-"}</dd>
        </div>
      </dl>
      <div className="graph-details-actions">
        {props.onShowFact && (
          <Button variant="default" fullWidth onClick={() => props.onShowFact?.(details.firstFactId)}>
            {t.showInFacts}
          </Button>
        )}
        {props.onAskAbout && ask && (
          <Button
            fullWidth
            color={agentLook(ask.agent).colour}
            onClick={() => props.onAskAbout?.(ask.agent, askAboutQuestion(node.label, lang))}
          >
            {t.askAbout(ask.name)}
          </Button>
        )}
      </div>
    </div>
  );
}

export function GraphTab(props: GraphTabProps) {
  const { evidence, citations } = props;
  const t = messages(useLang().lang).answer.graph;
  const graph = graphOf(evidence, citations);
  const [selected, setSelected] = useState<string | null>(null);
  if (graph.nodes.length === 0) {
    return (
      <Text c="dimmed" className="empty-note">
        {t.nothingToDraw}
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
          <Suspense fallback={<p className="graph-wait">{t.drawing}</p>}>
            <GraphCanvas graph={graph} selected={selected} onSelect={setSelected} />
          </Suspense>
        </div>
        <aside className="graph-details" aria-label={t.selectedNode}>
          <NativeSelect
            label={t.thingShown}
            size="xs"
            value={selected ?? ""}
            data={[{ value: "", label: t.noneChosen }, ...graph.nodes.map((n) => ({ value: n.id, label: n.label }))]}
            onChange={(e) => setSelected(e.currentTarget.value || null)}
          />
          {node ? (
            <Details graph={graph} node={node} props={props} />
          ) : (
            <Text size="sm" c="dimmed">
              {t.nothingChosen}
            </Text>
          )}
          <Text size="xs" c="dimmed">
            {t.pictureHint}
          </Text>
        </aside>
      </div>
      <ul className="graph-list" aria-label={t.asList}>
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
