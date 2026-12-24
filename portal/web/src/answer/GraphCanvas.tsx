// The picture of the Graph tab (web.md 5.4): React Flow, laid out with elkjs (layered, left to
// right). A person can pan (drag the background), zoom (wheel, pinch or the buttons) and drag a
// node; a link follows its nodes. Nothing is fetched. This module, React Flow, its stylesheet and
// elkjs are one chunk, loaded when the tab is first opened (GraphTab.tsx).
//
// Each node carries data-node-id; each link data-from, data-to and data-label.

import {
  BaseEdge,
  Controls,
  getSmoothStepPath,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import ELK, { type ElkNode } from "elkjs/lib/elk.bundled.js";
import { useEffect, useState } from "react";
import { colourOf, NODE_HEIGHT, nodeWidth, shortLabel, type Graph, type GraphNode } from "./graph";

type EntityNode = Node<{ entity: GraphNode }, "entity">;
type LinkEdge = Edge<{ from: string; to: string; label: string }, "link">;

function EntityBox({ data, width, height }: NodeProps<EntityNode>) {
  const { entity } = data;
  return (
    <div
      className="graph-node"
      data-node-id={entity.id}
      title={entity.cls ? `${entity.label} (${entity.cls} ${entity.id})` : entity.id}
      style={{ background: colourOf(entity.cls), width, height }}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} />
      {shortLabel(entity.label)}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
}

function LinkLine(props: EdgeProps<LinkEdge>) {
  const { id, sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition, data, markerEnd } = props;
  const [path, labelX, labelY] = getSmoothStepPath({ sourceX, sourceY, targetX, targetY, sourcePosition, targetPosition });
  return (
    <g className="graph-link" data-from={data?.from} data-to={data?.to} data-label={data?.label}>
      <BaseEdge
        id={id}
        path={path}
        markerEnd={markerEnd}
        label={data?.label}
        labelX={labelX}
        labelY={labelY}
        labelBgPadding={[4, 2]}
        labelBgBorderRadius={3}
      />
    </g>
  );
}

const NODE_TYPES = { entity: EntityBox };
const EDGE_TYPES = { link: LinkLine };

/** Node positions from elkjs; React Flow draws the links between the handles. */
export async function layout(graph: Graph): Promise<{ nodes: EntityNode[]; edges: LinkEdge[] }> {
  const elk = new ELK();
  const input: ElkNode = {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "layered",
      "elk.direction": "RIGHT",
      "elk.spacing.nodeNode": "24",
      "elk.layered.spacing.nodeNodeBetweenLayers": "90",
    },
    children: graph.nodes.map((n) => ({ id: n.id, width: nodeWidth(n.label), height: NODE_HEIGHT })),
    edges: graph.links.map((l, i) => ({ id: `link-${i}`, sources: [l.from], targets: [l.to] })),
  };
  const laid = await elk.layout(input);
  const at = new Map((laid.children ?? []).map((c) => [c.id, c]));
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
    };
  });
  const edges: LinkEdge[] = graph.links.map((l, i) => ({
    id: `link-${i}`,
    type: "link",
    source: l.from,
    target: l.to,
    data: { from: l.from, to: l.to, label: l.label },
    markerEnd: { type: MarkerType.ArrowClosed },
  }));
  return { nodes, edges };
}

export default function GraphCanvas({ graph }: { graph: Graph }) {
  // The layout of one graph (by its key); a layout of another graph is not shown.
  const key = JSON.stringify(graph);
  const [result, setResult] = useState<{ key: string; laid: Awaited<ReturnType<typeof layout>> | null } | null>(null);

  useEffect(() => {
    let live = true;
    layout(JSON.parse(key) as Graph).then(
      (laid) => live && setResult({ key, laid }),
      () => live && setResult({ key, laid: null }),
    );
    return () => {
      live = false;
    };
  }, [key]);

  if (result?.key !== key) return <p>Drawing the picture...</p>;
  if (!result.laid) return <p>The picture could not be drawn. The list below says the same.</p>;
  return (
    <figure
      className="graph"
      aria-label={`Picture of the cited facts: ${graph.nodes.length} things and ${graph.links.length} links. Drag to move, scroll to zoom.`}
    >
      <ReactFlow
        key={key}
        defaultNodes={result.laid.nodes}
        defaultEdges={result.laid.edges}
        nodeTypes={NODE_TYPES}
        edgeTypes={EDGE_TYPES}
        nodesConnectable={false}
        fitView
        minZoom={0.2}
        maxZoom={3}
      >
        <Controls showInteractive={false} />
      </ReactFlow>
    </figure>
  );
}
