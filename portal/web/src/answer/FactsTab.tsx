// The Facts tab (web.md 5.4): one row per fact of every envelope, cited facts first.
// A fact of a total names no entity and no record: "-" for source, owner, dates and quality.
// Branch 38: a Mantine table that scrolls on a narrow screen, the marker in the agent's colour,
// the source data product as a label with its owner beside it, the marks as badges.
// Branch 48: the marks derived and model-derived, and "stopped at the budget, N steps reached"
// for the facts of a traversal that did not finish.

import { Badge, Table, Text } from "@mantine/core";
import { useEffect, useRef } from "react";
import type { Citation, Envelope, EvidenceItem, Fact } from "../api/content";
import { formatDate, formatDateTime } from "../lib/dates";

interface Row {
  fact: Fact;
  marker: number | null;
  verified: boolean;
  totalFrom: string | null;
  stopped: Envelope["stopped"];
}

/** "stopped at the budget, N steps reached" (tokens.md 4.3), or at the node cap. */
export function stoppedText(stopped: NonNullable<Envelope["stopped"]>): string {
  const where = stopped.reason === "node_cap" ? "the node cap" : "the budget";
  return `stopped at ${where}, ${stopped.steps} ${stopped.steps === 1 ? "step" : "steps"} reached`;
}

export function factRows(evidence: EvidenceItem[], citations: Citation[]): Row[] {
  const markerOf = new Map<string, number>();
  for (const c of [...citations].sort((a, b) => a.marker - b.marker)) {
    if (!markerOf.has(c.fact_id)) markerOf.set(c.fact_id, c.marker);
  }
  const rows: Row[] = evidence.flatMap((item) =>
    item.envelope.facts.map((fact) => ({
      fact,
      marker: markerOf.get(fact.fact_id) ?? null,
      verified: item.verified,
      totalFrom: item.envelope.origin ? item.envelope.origin.region || item.envelope.origin.cell.toUpperCase() : null,
      stopped: item.envelope.stopped,
    })),
  );
  // cited facts first, in marker order; the others keep their order
  return rows
    .map((row, i) => ({ row, i }))
    .sort((a, b) => {
      const ma = a.row.marker ?? Number.POSITIVE_INFINITY;
      const mb = b.row.marker ?? Number.POSITIVE_INFINITY;
      return ma === mb ? a.i - b.i : ma - mb;
    })
    .map(({ row }) => row);
}

export function factDomId(factId: string): string {
  return `fact-${factId.replace(/[^A-Za-z0-9_-]/g, "_")}`;
}

function Values({ values }: { values: Fact["values"] }) {
  const entries = Object.entries(values);
  if (entries.length === 0) return <>-</>;
  return (
    <dl className="values">
      {entries.map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v === null ? "-" : String(v)}</dd>
        </div>
      ))}
    </dl>
  );
}

interface Props {
  evidence: EvidenceItem[];
  citations: Citation[];
  focusFactId: string | null;
}

export function FactsTab({ evidence, citations, focusFactId }: Props) {
  const rows = factRows(evidence, citations);
  const tableRef = useRef<HTMLTableElement>(null);

  useEffect(() => {
    if (!focusFactId) return;
    const row = tableRef.current?.querySelector<HTMLTableRowElement>(`#${factDomId(focusFactId)}`);
    row?.focus();
  }, [focusFactId]);

  if (rows.length === 0) {
    return (
      <Text c="dimmed" className="empty-note">
        No facts were used for this answer.
      </Text>
    );
  }
  return (
    <div className="table-scroll">
      <Table className="facts" ref={tableRef} verticalSpacing="sm" horizontalSpacing="sm">
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">Statement</th>
            <th scope="col">Values</th>
            <th scope="col">Source</th>
            <th scope="col">Valid</th>
            <th scope="col">Known at</th>
            <th scope="col">Quality</th>
            <th scope="col">Freshness</th>
            <th scope="col">Marks</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ fact, marker, verified, totalFrom, stopped }) => {
            const p = fact.provenance;
            const total = fact.subject.id === null && p.data_product === null;
            return (
              <tr
                key={fact.fact_id}
                id={factDomId(fact.fact_id)}
                tabIndex={-1}
                className={focusFactId === fact.fact_id ? "focused" : undefined}
              >
                <td>{marker !== null && <span className="fact-marker">{marker}</span>}</td>
                <td className="fact-statement">
                  {fact.statement}
                  {totalFrom && <span className="label"> total from the {totalFrom} cell</span>}
                </td>
                <td>
                  <Values values={fact.values} />
                </td>
                <td>
                  {total ? (
                    "-"
                  ) : (
                    <>
                      <span className="source-label">{p.data_product ?? "-"}</span>{" "}
                      <span className="source-owner">(owner {p.owner ?? "-"})</span>
                    </>
                  )}
                </td>
                <td>{total ? "-" : `${formatDate(p.valid_from)} to ${p.valid_to ? formatDate(p.valid_to) : "now"}`}</td>
                <td>{total ? "-" : formatDateTime(p.known_at)}</td>
                <td>{total || p.quality_score === null ? "-" : p.quality_score}</td>
                <td>{p.freshness_ok ? "fresh" : "stale"}</td>
                <td className="marks">
                  {verified && (
                    <Badge component="span" variant="light" color="ops" radius="sm" className="mark verified">
                      verified
                    </Badge>
                  )}
                  {fact.live && (
                    <Badge component="span" variant="light" color="trading" radius="sm" className="mark live">
                      live
                    </Badge>
                  )}
                  {p.synthetic && (
                    <Badge component="span" variant="light" color="gray" radius="sm" className="mark synthetic">
                      synthetic
                    </Badge>
                  )}
                  {fact.marks.map((mark) => (
                    <Badge key={mark} component="span" variant="light" color="research" radius="sm" className={`mark ${mark}`}>
                      {mark}
                    </Badge>
                  ))}
                  {stopped !== null && (
                    <Badge component="span" variant="light" color="orange" radius="sm" className="mark stopped">
                      {stoppedText(stopped)}
                    </Badge>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </Table>
    </div>
  );
}
