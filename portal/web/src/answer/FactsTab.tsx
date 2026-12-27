// The Facts tab (web.md 5.4): one row per fact of every envelope, cited facts first.
// A fact of a total names no entity and no record: "-" for source, owner, dates and quality.
// Branch 38: a Mantine table that scrolls on a narrow screen, the marker in the agent's colour,
// the source data product as a label with its owner beside it, the marks as badges.
// Branch 48: the marks derived and model-derived, and "stopped at the budget, N steps reached"
// for the facts of a traversal that did not finish.
// Branch 56b: facts of a query plan carry the mark "plan"; the tab then says, above the table, that
// the answer was built for this question and not by a reviewed query, and shows each plan.

import { Alert, Badge, Code, Table, Text } from "@mantine/core";
import { useEffect, useRef } from "react";
import type { Citation, Envelope, EvidenceItem, Fact } from "../api/content";
import { messages, useLang, type Lang } from "../i18n";
import { formatDate, formatDateTime } from "../lib/dates";

interface Row {
  fact: Fact;
  marker: number | null;
  verified: boolean;
  totalFrom: string | null;
  stopped: Envelope["stopped"];
}

/** "stopped at the budget, N steps reached" (tokens.md 4.3), or at the node cap. */
export function stoppedText(stopped: NonNullable<Envelope["stopped"]>, lang: Lang = "en"): string {
  return messages(lang).answer.facts.stopped(stopped.reason, stopped.steps);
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
  const { lang } = useLang();
  const t = messages(lang).answer.facts;
  const markWords: Record<string, string> = t.marks;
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
        {t.none}
      </Text>
    );
  }
  const plans = evidence.map((item) => item.envelope.plan).filter((p): p is string => p !== null);
  return (
    <div className="table-scroll">
      {plans.length > 0 && (
        <Alert className="plan-notice" color="orange" variant="light" title={t.planNotice} mb="sm">
          <Text size="sm">{t.planDetail}</Text>
          {plans.map((plan, i) => (
            <details key={i} className="plan">
              <summary>{plans.length > 1 ? `${t.planShow} ${i + 1}` : t.planShow}</summary>
              <Code block>{plan}</Code>
            </details>
          ))}
        </Alert>
      )}
      <Table className="facts" ref={tableRef} verticalSpacing="sm" horizontalSpacing="sm">
        <thead>
          <tr>
            <th scope="col">{t.columns.marker}</th>
            <th scope="col">{t.columns.statement}</th>
            <th scope="col">{t.columns.values}</th>
            <th scope="col">{t.columns.source}</th>
            <th scope="col">{t.columns.valid}</th>
            <th scope="col">{t.columns.knownAt}</th>
            <th scope="col">{t.columns.quality}</th>
            <th scope="col">{t.columns.freshness}</th>
            <th scope="col">{t.columns.marks}</th>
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
                  {totalFrom && <span className="label">{t.totalFrom(totalFrom)}</span>}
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
                      <span className="source-owner">{t.owner(p.owner ?? "-")}</span>
                    </>
                  )}
                </td>
                <td>
                  {total
                    ? "-"
                    : t.validRange(formatDate(p.valid_from, lang), p.valid_to ? formatDate(p.valid_to, lang) : t.now)}
                </td>
                <td>{total ? "-" : formatDateTime(p.known_at, lang)}</td>
                <td>{total || p.quality_score === null ? "-" : p.quality_score}</td>
                <td>{p.freshness_ok ? t.fresh : t.stale}</td>
                <td className="marks">
                  {verified && (
                    <Badge component="span" variant="light" color="ops" radius="sm" className="mark verified">
                      {t.marks.verified}
                    </Badge>
                  )}
                  {fact.live && (
                    <Badge component="span" variant="light" color="trading" radius="sm" className="mark live">
                      {t.marks.live}
                    </Badge>
                  )}
                  {p.synthetic && (
                    <Badge component="span" variant="light" color="gray" radius="sm" className="mark synthetic">
                      {t.marks.synthetic}
                    </Badge>
                  )}
                  {fact.marks.map((mark) => (
                    <Badge key={mark} component="span" variant="light" color="research" radius="sm" className={`mark ${mark}`}>
                      {markWords[mark] ?? mark}
                    </Badge>
                  ))}
                  {stopped !== null && (
                    <Badge component="span" variant="light" color="orange" radius="sm" className="mark stopped">
                      {stoppedText(stopped, lang)}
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
