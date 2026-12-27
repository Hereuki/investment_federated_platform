// The picture of the Graph tab (web.md 5.4): React Flow, laid out with elkjs (layered, left to
// right). A person can pan (drag the background), zoom (wheel, pinch or the buttons) and drag a
// node; a link follows its nodes. Nothing is fetched. This module, React Flow, its stylesheet and
// elkjs are one chunk, loaded when the tab is first opened (GraphTab.tsx).
//
// Each node carries data-node-id; each link data-from, data-to and data-label.
//
// Branch 38 (the approved mock-up "Answer, Graph tab"): each node shows its kind and its label in
// the kind's colour and shape (box, pill, dashed box; palette.ts), links carry their labels, a
// link to or from a factor is drawn in the factor colour, the background is dotted, the zoom and
// fit buttons sit bottom left, and the chosen node (click, or Enter on a focused node) is ringed
// and shown in the details panel beside the picture. Light and dark come from the theme's CSS
// variables (styles.css), not from React Flow's own colour modes.

import {
  Background,
  BackgroundVariant,
  BaseEdge,
  Controls,
  getSmoothStepPath,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import ELK, { type ElkNode } from "elkjs/lib/elk.bundled.js";
import { useCallback, useEffect, useRef, useState, type ComponentProps, type CSSProperties } from "react";
import { messages, useLang, type Lang } from "../i18n";
import { NODE_LOOKS } from "../theme/palette";
import { NODE_HEIGHT, nodeKind, nodeWidth, shortLabel, type Graph, type GraphNode } from "./graph";

type EntityNode = Node<{ entity: GraphNode }, "entity">;
type LinkEdge = Edge<{ from: string; to: string; label: string; factor: boolean }, "link">;

function EntityBox({ data, width, height, selected }: NodeProps<EntityNode>) {
  const { entity } = data;
  const kinds = messages(useLang().lang).answer.graph.kinds;
  const kind = nodeKind(entity);
  const look = NODE_LOOKS[kind];
  const style = {
    width,
    height,
    "--node-colour": `var(--ifp-node-${kind}-colour)`,
    "--node-fill": `var(--ifp-node-${kind}-fill)`,
  } as CSSProperties;
  return (
    <div
      className="graph-node"
      data-node-id={entity.id}
      data-kind={kind}
      data-shape={look.shape}
      data-selected={selected ? "true" : undefined}
      title={entity.cls ? `${entity.label} (${entity.cls} ${entity.id})` : entity.id}
      style={style}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <span className="graph-node-kind">{kinds[kind]}</span>
      <span className="graph-node-label">{shortLabel(entity.label)}</span>
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}

function LinkLine(props: EdgeProps<LinkEdge>) {
  const { id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data, markerEnd } = props;
  const [path, labelX, labelY] = getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition });
  const colour = data?.factor ? "var(--ifp-node-factor-colour)" : "var(--ifp-graph-link)";
  return (
    <g className="graph-link" data-from={data?.from} data-to={data?.to} data-label={data?.label}>
      <BaseEdge
        id={id}
        path={path}
        markerEnd={markerEnd}
        style={{ stroke: colour, strokeWidth: 1.5 }}
        label={data?.label}
        labelX={labelX}
        labelY={labelY}
        labelStyle={{ fill: data?.factor ? "var(--ifp-node-factor-colour)" : "var(--ifp-dimmed)", fontSize: 11 }}
        labelBgStyle={{ fill: "var(--ifp-card)", stroke: "var(--ifp-border)" }}
        labelBgPadding={[6, 2]}
        labelBgBorderRadius={6}
      />
    </g>
  );
}

type FlowProps = ComponentProps<typeof ReactFlow>;

const NODE_TYPES = { entity: EntityBox };
const EDGE_TYPES = { link: LinkLine };

/** Node positions from elkjs; React Flow draws the links between the handles. */
export async function layout(graph: Graph, lang: Lang = "en"): Promise<{ nodes: EntityNode[]; edges: LinkEdge[] }> {
  const kindNames = messages(lang).answer.graph.kinds;
  const elk = new ELK();
  const input: ElkNode = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.spacing.nodeNode": "28",
      "elk.layered.spacing.nodeNodeBetweenLayers": "90",
    },
    children: graph.nodes.map((n) => ({ id: n.id, width: nodeWidth(n.label), height: NODE_HEIGHT })),
    edges: graph.links.map((l, i) => ({ id: `link-${i}`, sources: [l.from], targets: [l.to] })),
  };
  const laid = await elk.layout(input);
  const at = new Map((laid.children ?? []).map((c) => [c.id, c]));
  const kinds = new Map(graph.nodes.map((n) => [n.id, nodeKind(n)]));
  const nodes: EntityNode[] = graph.nodes.map((n) => {
    const w = nodeWidth(n.label);
    return {
      id: n.id,
      type: "entity",
      position: { x: at.get(n.id)?.x ?? 0, y: at.get(n.id)?.y ?? 0 },
      data: { entity: n },
      width: w,
      height: NODE_HEIGHT,
      // Known before React Flow measures the node, so links are drawn at once.
      handles: [
        { type: "target", position: Position.Left, x: 0, y: NODE_HEIGHT / 2, width: 1, height: 1 },
        { type: "source", position: Position.Right, x: w, y: NODE_HEIGHT / 2, width: 1, height: 1 },
      ],
      connectable: false,
      ariaLabel: `${kindNames[kinds.get(n.id) ?? "other"]}: ${n.label}`,
    };
  });
  const edges: LinkEdge[] = graph.links.map((l, i) => {
    const factor = kinds.get(l.from) === "factor" || kinds.get(l.to) === "factor";
    return {
      id: `link-${i}`,
      type: "link",
      source: l.from,
      target: l.to,
      data: { from: l.from, to: l.to, label: l.label, factor },
      markerEnd: { type: MarkerType.ArrowClosed, color: factor ? "var(--ifp-node-factor-colour)" : "var(--ifp-graph-link)" },
    };
  });
  return { nodes, edges };
}

/** Keeps React Flow's selection the same as the details panel's (a choice made in the list). */
function SelectionSync({ selected }: { selected: string | null }) {
  const flow = useReactFlow();
  useEffect(() => {
    // Only when React Flow's selection differs: an unchanged list would update its store for nothing.
    const differs = flow.getNodes().some((n) => Boolean(n.selected) !== (n.id === selected));
    if (differs) flow.setNodes((nodes) => nodes.map((n) => ({ ...n, selected: n.id === selected })));
  }, [flow, selected]);
  return null;
}

export default function GraphCanvas({
  graph,
  selected = null,
  onSelect,
}: {
  graph: Graph;
  selected?: string | null;
  onSelect?: (id: string | null) => void;
}) {
  const { lang } = useLang();
  const t = messages(lang).answer.graph;
  // The layout of one graph in one language (by its key); a layout of another graph is not shown.
  const key = JSON.stringify({ graph, lang });
  const [result, setResult] = useState<{ key: string; laid: Awaited<ReturnType<typeof layout>> | null } | null>(null);
  // React Flow asks for a stable selection handler (a new one each render makes it loop).
  const select = useRef(onSelect);
  useEffect(() => {
    select.current = onSelect;
  }, [onSelect]);
  const onSelectionChange = useCallback(({ nodes }: { nodes: Node[] }) => select.current?.(nodes[0]?.id ?? null), []);

  useEffect(() => {
    let live = true;
    const input = JSON.parse(key) as { graph: Graph; lang: Lang };
    layout(input.graph, input.lang).then(
      (laid) => live && setResult({ key, laid }),
      () => live && setResult({ key, laid: null }),
    );
    return () => {
      live = false;
    };
  }, [key]);

  if (result?.key !== key) return <p className="graph-wait">{t.drawing}</p>;
  if (!result.laid) return <p className="graph-wait">{t.couldNotDraw}</p>;
  return (
    <figure
      className="graph"
      aria-label={t.picture(graph.nodes.length, graph.links.length)}
    >
      <ReactFlow
        key={key}
        defaultNodes={result.laid.nodes}
        defaultEdges={result.laid.edges}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        nodesConnectable={false}
        onSelectionChange={onSelectionChange}
        fitView
        minZoom={0.2}
        maxZoom={3}
        ariaLabelConfig={(t.flowLabels ?? undefined) as FlowProps["ariaLabelConfig"]}
      >
        <Background variant={BackgroundVariant.Dots} gap={18} size={1} />
        <Controls showInteractive={false} position="bottom-left" />
        <SelectionSync selected={selected} />
      </ReactFlow>
    </figure>
  );
}
