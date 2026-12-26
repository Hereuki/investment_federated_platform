// Branch 48 (WEB-30 at L1): the marks of Research's graph operations on the Facts and Graph tabs.
// A fact of reach, paths, communities or shared neighbours is marked derived; a fact of the
// embedding similarity model-derived; a traversal that ended at its budget says how many steps it
// reached. Field names: the envelope's `completion` {state, reason, steps_reached} and the fact's
// `marks` (tokens.md 4.3 and 4.4, branch 41).
import { screen, within } from "@testing-library/react";
import { render } from "../test/render";
import { describe, expect, it } from "vitest";
import { readEvidenceItem, type EvidenceItem } from "../api/content";
import { ENVELOPE, FACT } from "../test/fixtures";
import { FactsTab, stoppedText } from "./FactsTab";
import { DERIVED_NOTE, GraphMarks, MODEL_DERIVED_NOTE } from "./GraphTab";

const REACH = {
  ...FACT,
  fact_id: `${ENVELOPE.envelope_id}:1`,
  statement: "Cobalt Semiconductors Inc is in the supply chain of Halcyon Robotics AG at step 1.",
  subject: { class: "ifp:Issuer", id: "ISS-GL-0003", label: "Cobalt Semiconductors Inc" },
  values: { reached: "ISS-GL-0003", via: "ISS-GL-0042" },
  marks: ["derived"],
};
const SIMILAR = {
  ...FACT,
  fact_id: `${ENVELOPE.envelope_id}:2`,
  statement: "Brightwater Utilities plc has a graph embedding close to that of Northwind Energy SE.",
  subject: { class: "ifp:Issuer", id: "ISS-GL-0002", label: "Brightwater Utilities plc" },
  values: { node: "ISS-GL-0001", similar: "ISS-GL-0002", score: "0.859" },
  marks: ["derived", "model-derived", "made-up"],
};

function evidence(envelope: Record<string, unknown>): EvidenceItem[] {
  const item = readEvidenceItem({ verified: true, envelope });
  if (!item) throw new Error("bad fixture");
  return [item];
}

describe("the marks of graph answers (branch 48)", () => {
  it("reads the marks it knows and drops any other text", () => {
    const [item] = evidence({ ...ENVELOPE, kind: "algorithm", facts: [SIMILAR] });
    expect(item.envelope.facts[0].marks).toEqual(["derived", "model-derived"]);
    expect(evidence({ ...ENVELOPE })[0].envelope.facts[0].marks).toEqual([]);
  });

  it("reads a traversal that stopped, and none for a complete one", () => {
    const stopped = (completion: unknown) =>
      evidence({ ...ENVELOPE, kind: "traversal", completion })[0].envelope.stopped;
    expect(stopped({ state: "stopped", reason: "budget", steps_reached: 4 })).toEqual({ reason: "budget", steps: 4 });
    expect(stopped({ state: "complete", reason: null, steps_reached: 2 })).toBeNull();
    expect(evidence({ ...ENVELOPE })[0].envelope.stopped).toBeNull();
    expect(stoppedText({ reason: "budget", steps: 1 })).toBe("stopped at the budget, 1 step reached");
    expect(stoppedText({ reason: "node_cap", steps: 3 })).toBe("stopped at the node cap, 3 steps reached");
  });

  it("shows derived, model-derived and stopped at the budget as badges in the Facts tab", () => {
    const ev = evidence({
      ...ENVELOPE,
      kind: "traversal",
      facts: [REACH, SIMILAR],
      completion: { state: "stopped", reason: "budget", steps_reached: 3 },
    });
    render(<FactsTab evidence={ev} citations={[]} focusFactId={null} />);
    const reach = within(screen.getByText(REACH.statement).closest("tr") as HTMLElement);
    expect(reach.getByText("derived").closest(".mark.derived")).not.toBeNull();
    expect(reach.queryByText("model-derived")).toBeNull();
    expect(reach.getByText("stopped at the budget, 3 steps reached")).toBeTruthy();
    const similar = within(screen.getByText(SIMILAR.statement).closest("tr") as HTMLElement);
    expect(similar.getByText("model-derived")).toBeTruthy();
    expect(similar.getByText("derived")).toBeTruthy();
    expect(similar.queryByText("made-up")).toBeNull();
  });

  it("says the marks once above the picture in the Graph tab, and nothing for plain facts", () => {
    const ev = evidence({
      ...ENVELOPE,
      kind: "traversal",
      facts: [REACH, SIMILAR],
      completion: { state: "stopped", reason: "budget", steps_reached: 2 },
    });
    const { container } = render(<GraphMarks evidence={ev} />);
    expect(container.textContent).toContain(DERIVED_NOTE);
    expect(container.textContent).toContain(MODEL_DERIVED_NOTE);
    expect(container.textContent).toContain("Not complete: stopped at the budget, 2 steps reached.");
    const plain = render(<GraphMarks evidence={evidence({ ...ENVELOPE })} />);
    expect(plain.container.textContent).toBe("");
  });
});
