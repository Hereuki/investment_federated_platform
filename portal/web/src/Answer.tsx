// A finished answer: the text with its markers, the facts behind it, the route and the receipt
// (docs/contracts/api/web.md, 5.4). Drawn only from what the platform returned.

import type { TurnView } from "./api/turnStream";
import { formatUtc } from "./api/turnStream";

type Data = Record<string, any>;

export interface FactRow {
  marker: number | null;
  fact: Data;
  verified: boolean;
}

/** Every fact of every envelope, cited facts first (in marker order). */
export function factRows(view: Pick<TurnView, "evidence" | "citations">): FactRow[] {
  const markerOf = new Map<string, number>();
  for (const c of view.citations) if (c.fact_id) markerOf.set(c.fact_id, c.marker);
  const rows: FactRow[] = [];
  for (const e of view.evidence) {
    for (const fact of e.envelope?.facts ?? []) {
      rows.push({ marker: markerOf.get(fact.fact_id) ?? null, fact, verified: e.verified });
    }
  }
  return rows.sort((a, b) => (a.marker ?? Infinity) - (b.marker ?? Infinity));
}

export function isSynthetic(view: Pick<TurnView, "evidence">): boolean {
  return view.evidence.some(
    (e) => e.envelope?.build?.synthetic || (e.envelope?.facts ?? []).some((f: Data) => f.provenance?.synthetic),
  );
}

function modelLine(model: Data | undefined): string {
  if (!model) return "Model: unknown";
  const kind = model.route === "hosted" ? "Hosted" : "Local";
  const engine = model.engine === "stub" ? " (stub model)" : "";
  const where = model.route === "hosted" ? "ran outside the cell" : `ran in the ${model.ran_in ?? "cell"}`;
  return `${kind} model ${model.name ?? ""}${engine}, ${where}`;
}

export function AnswerView({ view, question }: { view: TurnView; question?: string }) {
  const rows = factRows(view);
  const receipt = view.receipt ?? {};
  return (
    <section className="answer">
      {isSynthetic(view) && <p className="notice synthetic">Synthetic data: every value below is made up for the demonstration.</p>}
      {receipt.evidence_state === "verified" && <p className="banner ok">Evidence verified</p>}
      {receipt.evidence_state === "incomplete" && (
        <p className="banner warn">
          Evidence incomplete: {receipt.dropped_items} item(s) could not be checked and were left out
        </p>
      )}
      {question && <p className="question">{question}</p>}
      <p className="text">{view.text}</p>

      <h3>Facts</h3>
      <table className="facts">
        <thead>
          <tr>
            <th>#</th>
            <th>Statement</th>
            <th>Source</th>
            <th>Valid from</th>
            <th>Known at</th>
            <th>Checks</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.fact.fact_id}>
              <td>{r.marker ?? ""}</td>
              <td>{r.fact.statement}</td>
              <td>
                {r.fact.provenance?.data_product} ({r.fact.provenance?.owner})
              </td>
              <td>{r.fact.provenance?.valid_from}</td>
              <td>{formatUtc(r.fact.provenance?.known_at)}</td>
              <td>
                {[r.verified ? "verified" : "not verified", r.fact.provenance?.synthetic ? "synthetic" : null, r.fact.live ? "live" : null]
                  .filter(Boolean)
                  .join(", ")}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>Receipt</h3>
      <dl className="receipt">
        <dt>Audit reference</dt>
        <dd className="ref">{receipt.audit_ref ?? view.done?.receipt_ref ?? "none"}</dd>
        <dt>Agent</dt>
        <dd>{view.route?.display_name ?? "unknown"}</dd>
        <dt>Model route</dt>
        <dd>{modelLine(receipt.model)}</dd>
        <dt>Operations</dt>
        <dd>{(receipt.operations ?? []).map((o: Data) => `${o.name} ${o.template_version}`).join(", ") || "none"}</dd>
        <dt>View built</dt>
        <dd>{(receipt.builds ?? []).map((b: Data) => formatUtc(b.built_at)).join(", ") || "unknown"}</dd>
      </dl>
    </section>
  );
}
