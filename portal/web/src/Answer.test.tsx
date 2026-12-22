import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AnswerView, factRows } from "./Answer";
import { emptyTurn } from "./api/turnStream";

const fact = (n: number, statement: string) => ({
  fact_id: `env_1:${n}`,
  statement,
  provenance: { data_product: "derived.factor_exposures", owner: "risk-data", valid_from: "2026-12-18", known_at: "2026-12-18T18:00:00Z", synthetic: true },
  live: false,
});

const view = {
  ...emptyTurn(),
  route: { agent: "risk", display_name: "Risk agent", routed: "automatic" },
  evidence: [{ verified: true, envelope: { envelope_id: "env_1", build: { synthetic: true }, facts: [fact(1, "Uncited fact."), fact(2, "Momentum moved -0.06.")] } }],
  text: "Momentum moved most [1].",
  citations: [{ marker: 1, fact_id: "env_1:2", verified: true }],
  receipt: {
    audit_ref: "evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6",
    evidence_state: "verified",
    dropped_items: 0,
    model: { route: "local", engine: "stub", name: "stub-model", ran_in: "EU cell", plan_mode: "guided" },
    operations: [{ name: "portfolio_factor_exposure_changes", template_version: "1.0.0" }],
    builds: [{ built_at: "2026-12-21T08:40:58Z" }],
  },
  done: { status: "answered", receipt_ref: "evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6", evidence_state: "verified" },
};

describe("the answer view", () => {
  it("lists cited facts first, with their marker", () => {
    const rows = factRows(view);
    expect(rows.map((r) => [r.marker, r.fact.fact_id])).toEqual([[1, "env_1:2"], [null, "env_1:1"]]);
  });

  it("shows the text, the facts, the synthetic notice, the route and the receipt reference", () => {
    const html = renderToStaticMarkup(<AnswerView view={view} question="Which factor exposures moved most?" />);
    expect(html).toContain("Momentum moved most [1].");
    expect(html).toContain("Momentum moved -0.06.");
    expect(html).toContain("Synthetic data");
    expect(html).toContain("Evidence verified");
    expect(html).toContain("Local model stub-model (stub model), ran in the EU cell");
    expect(html).toContain("evt_1a2b3c4d5e6f47a8b9c0d1e2f3a4b5c6");
    expect(html).toContain("Risk agent");
  });

  it("says when evidence is incomplete and shows no synthetic notice without synthetic data", () => {
    const html = renderToStaticMarkup(
      <AnswerView view={{ ...view, evidence: [], receipt: { ...view.receipt, evidence_state: "incomplete", dropped_items: 2 } }} />,
    );
    expect(html).toContain("Evidence incomplete: 2 item(s)");
    expect(html).not.toContain("Synthetic data");
  });
});
