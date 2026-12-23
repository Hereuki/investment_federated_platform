// The Facts tab (web.md 5.4): one row per fact of every envelope, cited facts first.
// A fact of a total names no entity and no record: "-" for source, owner, dates and quality.

import { useEffect, useRef } from "react";
import type { Citation, EvidenceItem, Fact } from "../api/content";
import { formatDate, formatDateTime } from "../lib/dates";

interface Row {
  fact: Fact;
  marker: number | null;
  verified: boolean;
  totalFrom: string | null;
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

  if (rows.length === 0) return <p>No facts were used for this answer.</p>;
  return (
    <table className="facts" ref={tableRef}>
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
        {rows.map(({ fact, marker, verified, totalFrom }) => {
          const p = fact.provenance;
          const total = fact.subject.id === null && p.data_product === null;
          return (
            <tr
              key={fact.fact_id}
              id={factDomId(fact.fact_id)}
              tabIndex={-1}
              className={focusFactId === fact.fact_id ? "focused" : undefined}
            >
              <td>{marker ?? ""}</td>
              <td>
                {fact.statement}
                {totalFrom && <span className="label"> total from the {totalFrom} cell</span>}
              </td>
              <td>
                <Values values={fact.values} />
              </td>
              <td>
                {total ? "-" : `${p.data_product ?? "-"} (owner ${p.owner ?? "-"})`}
              </td>
              <td>{total ? "-" : `${formatDate(p.valid_from)} to ${p.valid_to ? formatDate(p.valid_to) : "now"}`}</td>
              <td>{total ? "-" : formatDateTime(p.known_at)}</td>
              <td>{total || p.quality_score === null ? "-" : p.quality_score}</td>
              <td>{p.freshness_ok ? "fresh" : "stale"}</td>
              <td className="marks">
                {verified && <span className="mark verified">verified</span>}
                {fact.live && <span className="mark live">live</span>}
                {p.synthetic && <span className="mark synthetic">synthetic</span>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
