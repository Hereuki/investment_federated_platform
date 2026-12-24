// The answer and its Evidence tabs: WEB-04 (shading), WEB-05 (time pair in words), WEB-06
// (withheld counts only), and the Facts and Receipt tabs drawn from portal.md 7.4 (W3).
import { fireEvent, screen, within } from "@testing-library/react";
import { render } from "../test/render";
import { describe, expect, it, vi } from "vitest";
import { readEvidenceItem, readReceipt, readWithheld, type EvidenceItem, type FiledAnswer } from "../api/content";
import { analyseAnswer, splitSentences } from "../lib/sentences";
import { ENVELOPE, ENVELOPE_ID, FACT, QUESTION, RECEIPT } from "../test/fixtures";
import { AnswerText, NOT_BACKED } from "./AnswerText";
import { AnswerView } from "./AnswerView";
import { graphOf } from "./graph";
import { FactsTab } from "./FactsTab";
import { ReceiptTab } from "./ReceiptTab";
import { TimeTab, timePairWords } from "./TimeTab";
import { WithheldTab } from "./WithheldTab";

const evidence = (envelope: unknown = ENVELOPE, verified = true): EvidenceItem[] => {
  const item = readEvidenceItem({ verified, envelope });
  if (!item) throw new Error("bad fixture");
  return [item];
};

const receipt = (overrides: Record<string, unknown> = {}) => {
  const r = readReceipt({ ...RECEIPT, ...overrides });
  if (!r) throw new Error("bad fixture");
  return r;
};

describe("the sentence rule", () => {
  it("ends a sentence at . ! ? before white space or the end, not inside a number, and keeps the markers after it", () => {
    expect(splitSentences("Value is 0.42 [1]. Size is up! [2] [3] Is it? Yes")).toEqual([
      "Value is 0.42 [1].",
      "Size is up! [2] [3]",
      "Is it?",
      "Yes",
    ]);
  });

  it("backs a sentence only by a marker whose citation is verified", () => {
    const s = analyseAnswer("A [1]. B. C [2].", [
      { marker: 1, fact_id: "f:1", verified: true },
      { marker: 2, fact_id: "f:2", verified: false },
    ]);
    expect(s.map((x) => x.backed)).toEqual([true, false, false]);
  });
});

describe("AnswerText (WEB-04, W4)", () => {
  const citations = [
    { marker: 1, fact_id: `${ENVELOPE_ID}:1`, verified: true },
    { marker: 2, fact_id: `${ENVELOPE_ID}:2`, verified: false },
  ];

  it('shades a sentence without a citation "not backed by a cited fact"', () => {
    const { container } = render(
      <AnswerText text="Value is 0.42 [1]. The market was calm." citations={citations} onMarker={() => {}} />,
    );
    const sentences = container.querySelectorAll(".sentence");
    expect(sentences).toHaveLength(2);
    expect(sentences[0].classList.contains("unbacked")).toBe(false);
    expect(sentences[0].textContent).not.toContain(NOT_BACKED);
    expect(sentences[1].classList.contains("unbacked")).toBe(true);
    expect(sentences[1].textContent).toContain(NOT_BACKED);
  });

  it("shades a sentence whose only citation is not verified", () => {
    const { container } = render(<AnswerText text="Size is 0.18 [2]." citations={citations} onMarker={() => {}} />);
    expect(container.querySelector(".sentence")?.classList.contains("unbacked")).toBe(true);
    expect(container.textContent).toContain(NOT_BACKED);
  });

  it("turns each marker into a numbered link that reports its number", () => {
    const onMarker = vi.fn<(marker: number) => void>();
    render(<AnswerText text="Value is 0.42 [1]." citations={citations} onMarker={onMarker} />);
    fireEvent.click(screen.getByRole("button", { name: "Fact 1" }));
    expect(onMarker).toHaveBeenCalledWith(1);
    expect(screen.queryByText("[1]")).toBeNull();
  });
});

describe("TimeTab (WEB-05)", () => {
  it('writes "True as of 18 Dec 2026, as known on 21 Dec 2026"', () => {
    render(<TimeTab evidence={evidence()} builds={receipt().builds} />);
    expect(screen.getByText("True as of 18 Dec 2026, as known on 21 Dec 2026")).toBeTruthy();
    expect(timePairWords("2026-12-18", "2026-12-21T08:40:11Z")).toBe("True as of 18 Dec 2026, as known on 21 Dec 2026");
  });

  it("states the build's age against what the agent accepts, and live values", () => {
    const live = { ...ENVELOPE, facts: [{ ...FACT, live: true }] };
    render(<TimeTab evidence={evidence(live)} builds={receipt().builds} />);
    expect(
      screen.getByText("View built 21 Dec 2026 08:40 UTC, 35 minutes old; this agent accepts views up to 7 days old"),
    ).toBeTruthy();
    expect(screen.getByText("Includes live values")).toBeTruthy();
  });
});

describe("WithheldTab (WEB-06, WB7)", () => {
  it('says "12 items are outside your view" and the standing notice, and nothing else', () => {
    const withheld = readWithheld({
      items_outside_view: 12,
      standing_restriction_notice: true,
      sources_left_out: [],
      // fields that must never reach the screen: per answer, per type, per entity
      items_outside_this_answer: 3,
      by_type: { "ifp:Issuer": 7 },
      restricted_entities: ["ISS-0042"],
    });
    const { container } = render(<WithheldTab withheld={withheld} />);
    const lines = [...container.querySelectorAll("p")].map((p) => p.textContent);
    expect(lines).toEqual([
      "12 items are outside your view. They sit behind information barriers you are not on the inside of. This number describes the whole view, not this answer.",
      "Restrictions in this cell have changed since this view was built. Some results may be unavailable until the next build.",
    ]);
    expect(container.textContent).not.toMatch(/\b3\b|\b7\b|ISS-0042|Issuer/);
  });

  it("says nothing is outside the view for 0, and names each source left out", () => {
    const withheld = readWithheld({ items_outside_view: 0, standing_restriction_notice: false, sources_left_out: ["raw.ratings"] });
    const { container } = render(<WithheldTab withheld={withheld} />);
    expect(container.textContent).toContain("Nothing in this area is outside your view.");
    expect(container.textContent).toContain(
      "raw.ratings is not part of this view: it does not record when its data became known, so it cannot be shown for an earlier date.",
    );
  });
});

describe("FactsTab (W3)", () => {
  it("draws each field of a fact: marker, statement, values, source and owner, dates, quality, freshness, marks", () => {
    render(<FactsTab evidence={evidence()} citations={[{ marker: 1, fact_id: FACT.fact_id, verified: true }]} focusFactId={null} />);
    const row = screen.getByText(FACT.statement).closest("tr");
    expect(row).not.toBeNull();
    const cells = within(row as HTMLElement);
    expect(cells.getByText("1")).toBeTruthy();
    expect(cells.getByText("PRT-EU-M001")).toBeTruthy();
    // branch 38: the data product as a label, its owner beside it
    expect(cells.getByText("derived.factor_exposures").className).toContain("source-label");
    expect(cells.getByText("(owner risk-data)")).toBeTruthy();
    expect(cells.getByText("18 Dec 2026 to now")).toBeTruthy();
    expect(cells.getByText("18 Dec 2026 18:00 UTC")).toBeTruthy();
    expect(cells.getByText("1.000")).toBeTruthy();
    expect(cells.getByText("fresh")).toBeTruthy();
    expect(cells.getByText("verified")).toBeTruthy();
    expect(cells.getByText("synthetic")).toBeTruthy();
    expect(cells.queryByText("live")).toBeNull();
  });

  it("lists cited facts first, and has no verified mark for an envelope that is not verified", () => {
    const second = { ...FACT, fact_id: `${ENVELOPE_ID}:2`, statement: "Second fact." };
    const env = { ...ENVELOPE, facts: [FACT, second] };
    const { container } = render(
      <FactsTab evidence={evidence(env, false)} citations={[{ marker: 1, fact_id: second.fact_id, verified: false }]} focusFactId={null} />,
    );
    const rows = [...container.querySelectorAll("tbody tr")];
    expect(rows[0].textContent).toContain("Second fact.");
    expect(container.textContent).not.toContain("verified");
  });

  it('shows "-" for the source, owner, dates and quality of a total', () => {
    const total = {
      ...FACT,
      subject: { class: null, id: null, label: "All mandates" },
      provenance: { ...FACT.provenance, data_product: null, owner: null, valid_from: null, known_at: null, quality_score: null },
    };
    const { container } = render(
      <FactsTab evidence={evidence({ ...ENVELOPE, facts: [total] })} citations={[]} focusFactId={null} />,
    );
    const cells = [...container.querySelectorAll("tbody td")].map((td) => td.textContent);
    expect(cells.slice(3, 7)).toEqual(["-", "-", "-", "-"]);
  });
});

describe("ReceiptTab (W3)", () => {
  it("draws the audit reference, the model and where it ran, plan mode, operations, versions and builds", () => {
    const { container } = render(<ReceiptTab receipt={receipt()} />);
    expect(container.textContent).toContain(RECEIPT.audit_ref);
    expect(screen.getByRole("button", { name: `Copy ${RECEIPT.audit_ref}` })).toBeTruthy();
    expect(container.textContent).toContain("Local model Qwen3-4B-Q4_K_M, ran in the EU cell");
    expect(container.textContent).toContain("guided");
    expect(container.textContent).toContain("portfolio_factor_exposures, template version 1.0.0");
    for (const v of ["sha256:aa11", "sha256:bb22", "sha256:cc33"]) expect(container.textContent).toContain(v);
    expect(container.textContent).toContain("b_2f4a6c8e0b1d3f5a7c9e1b3d5f7a9c1e");
  });

  it("says a hosted model ran outside the cell", () => {
    const { container } = render(<ReceiptTab receipt={receipt({ model: { route: "hosted", engine: "hosted_api", name: "claude", ran_in: "outside", plan_mode: "guided" } })} />);
    expect(container.textContent).toContain("Hosted model claude, ran outside the cell");
  });

  it("is no receipt without an audit reference or an evidence state", () => {
    expect(readReceipt({ ...RECEIPT, audit_ref: null })).toBeNull();
    expect(readReceipt({ ...RECEIPT, evidence_state: "unknown" })).toBeNull();
  });
});

describe("AnswerView", () => {
  const filed = (state: "verified" | "incomplete", dropped = 0): FiledAnswer => ({
    question: QUESTION,
    answer: { text: "Value is 0.42 [1].", citations: [{ marker: 1, fact_id: FACT.fact_id, verified: true }] },
    evidence: evidence(),
    withheld: readWithheld({ items_outside_view: 117, standing_restriction_notice: false, sources_left_out: [] }),
    receipt: receipt({ evidence_state: state, dropped_items: dropped }),
  });

  it('shows "Evidence verified" from the receipt, and the five tabs', () => {
    render(<AnswerView filed={filed("verified")} idPrefix="t" />);
    expect(screen.getByText("Evidence verified")).toBeTruthy();
    // the five tabs in order, each named by its name alone (branch 38: a count beside three of them)
    const tabs = screen.getAllByRole("tab");
    expect(tabs).toHaveLength(5);
    for (const [i, name] of ["Facts", "Graph", "Time", "Withheld", "Receipt"].entries()) {
      expect(screen.getByRole("tab", { name })).toBe(tabs[i]);
    }
  });

  it("shows the counts beside Facts, Graph and Withheld, and says them to a screen reader (branch 38)", () => {
    render(<AnswerView filed={filed("verified")} idPrefix="t" />);
    const count = (name: string) => screen.getByRole("tab", { name }).querySelector(".tab-count")?.textContent ?? null;
    const drawn = String(graphOf(evidence(), [{ marker: 1, fact_id: FACT.fact_id, verified: true }]).nodes.length);
    expect([count("Facts"), count("Graph"), count("Time"), count("Withheld"), count("Receipt")]).toEqual([
      "1",
      drawn,
      null,
      "117",
      null,
    ]);
    const described = (name: string) =>
      document.getElementById(screen.getByRole("tab", { name }).getAttribute("aria-describedby") ?? "")?.textContent;
    expect(described("Facts")).toBe("1 fact");
    expect(described("Withheld")).toBe("117 items outside your view");
  });

  it("shows the dates and the model as labels under the answer (branch 38)", () => {
    render(<AnswerView filed={filed("verified")} idPrefix="t" />);
    const answer = screen.getByRole("region", { name: "Answer" });
    expect(within(answer).getByText("True as of 18 Dec 2026")).toBeTruthy();
    expect(within(answer).getByText("As known on 21 Dec 2026")).toBeTruthy();
    expect(within(answer).getByText("Local model Qwen3-4B-Q4_K_M, ran in the EU cell")).toBeTruthy();
  });

  it("shows the amber banner when the evidence is incomplete", () => {
    render(<AnswerView filed={filed("incomplete", 2)} idPrefix="t" />);
    expect(screen.getByText("Evidence incomplete: 2 item(s) could not be checked and were left out")).toBeTruthy();
    expect(screen.queryByText("Evidence verified")).toBeNull();
  });

  it("a marker opens the Facts tab at that fact", () => {
    render(<AnswerView filed={filed("verified")} idPrefix="t" />);
    fireEvent.click(screen.getByRole("tab", { name: "Receipt" }));
    expect(screen.queryByText(FACT.statement)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Fact 1" }));
    const row = screen.getByText(FACT.statement).closest("tr");
    expect(row?.classList.contains("focused")).toBe(true);
    expect(document.activeElement).toBe(row);
  });
});
