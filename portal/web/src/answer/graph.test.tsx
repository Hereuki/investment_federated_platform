// The Graph tab (web.md 5.4, WEB-24 at L1): nodes and links only from the cited facts of the
// answer, by the rule of web.md; laid out with elkjs; nothing fetched.
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { readEvidenceItem, type Citation, type EvidenceItem } from "../api/content";
import { ENVELOPE, FACT } from "../test/fixtures";
import { colourOf, graphOf, GraphTab, ID_SHAPE, shortLabel } from "./GraphTab";

const OTHER = {
  ...FACT,
  fact_id: `${ENVELOPE.envelope_id}:2`,
  subject: { class: "ifp:Portfolio", id: "PRT-EU-M001", label: "M-EU-001 portfolio" },
  values: { mandate: "MDT-EU-M001", benchmark: "MSCI World", currency: "EUR", weight: "0.42" },
};
const UNCITED = {
  ...FACT,
  fact_id: `${ENVELOPE.envelope_id}:3`,
  subject: { class: "ifp:Issuer", id: "ISS-GL-0042", label: "Not cited plc" },
  values: { sector: "SEC-ENERGY" },
};
const TOTAL = {
  ...FACT,
  fact_id: `${ENVELOPE.envelope_id}:4`,
  subject: { class: null, id: null, label: null },
  values: { holdings: "12", band: "BND-A" },
};

function evidence(): EvidenceItem[] {
  const item = readEvidenceItem({ verified: true, envelope: { ...ENVELOPE, facts: [FACT, OTHER, UNCITED, TOTAL] } });
  if (!item) throw new Error("bad fixture");
  return [item];
}

const cite = (...n: number[]): Citation[] =>
  n.map((i) => ({ marker: i, fact_id: `${ENVELOPE.envelope_id}:${i}`, verified: true }));

describe("the graph rule", () => {
  it("draws one node per distinct subject of a cited fact, and a node and link for each id-shaped value", () => {
    const g = graphOf(evidence(), cite(1, 2, 4));
    expect(g.nodes.map((n) => n.id).sort()).toEqual(
      ["FAC-VALUE", "FEX-PRT-EU-M001-FAC-VALUE", "MDT-EU-M001", "PRT-EU-M001"].sort(),
    );
    expect(g.links).toEqual([
      { from: "FEX-PRT-EU-M001-FAC-VALUE", to: "PRT-EU-M001", label: "portfolio" },
      { from: "FEX-PRT-EU-M001-FAC-VALUE", to: "FAC-VALUE", label: "factor" },
      { from: "PRT-EU-M001", to: "MDT-EU-M001", label: "mandate" },
    ]);
    expect(g.nodes.find((n) => n.id === "PRT-EU-M001")).toEqual({ id: "PRT-EU-M001", label: "M-EU-001 portfolio", cls: "ifp:Portfolio" });
    expect(g.nodes.find((n) => n.id === "FAC-VALUE")?.cls).toBeNull();
  });

  it("ignores facts that are not cited and facts of a total (no subject id)", () => {
    const g = graphOf(evidence(), cite(4));
    expect(g).toEqual({ nodes: [], links: [] });
    expect(graphOf(evidence(), cite(1)).nodes.some((n) => n.id === "ISS-GL-0042")).toBe(false);
  });

  it("takes only string values shaped like an id or equal to another node's id", () => {
    expect(ID_SHAPE.test("PRT-EU-M001")).toBe(true);
    expect(ID_SHAPE.test("M-EU-001")).toBe(false);
    expect(ID_SHAPE.test("MSCI World")).toBe(false);
    expect(ID_SHAPE.test("EUR")).toBe(false);
    expect(ID_SHAPE.test("0.42")).toBe(false);
    expect(colourOf("ifp:Portfolio")).toBe(colourOf("ifp:Portfolio"));
    expect(colourOf(null)).toBe("#6b7280");
    expect(shortLabel("Aurora Global Equity Fund / Cobalt Semiconductors Inc ordinary shares")).toBe(
      "Aurora Global Equity Fund / Cob\u2026",
    );
    expect(shortLabel("M-EU-001 portfolio")).toBe("M-EU-001 portfolio");
  });
});

describe("the Graph tab", () => {
  it("lays the picture out and marks each node and link with its ids; it fetches nothing", { timeout: 20_000 }, async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const { container } = render(<GraphTab evidence={evidence()} citations={cite(1, 2)} idPrefix="t1" />);
    // The layout library is loaded and run on first use: allow it more than the default second.
    const picture = await screen.findByRole("img", { name: "Picture of the cited facts: 4 things and 3 links" }, { timeout: 15_000 });
    expect(picture.getAttribute("class")).toBe("graph");
    const nodes = [...container.querySelectorAll("[data-node-id]")].map((e) => e.getAttribute("data-node-id"));
    expect(nodes.sort()).toEqual(["FAC-VALUE", "FEX-PRT-EU-M001-FAC-VALUE", "MDT-EU-M001", "PRT-EU-M001"].sort());
    const links = [...container.querySelectorAll("[data-from]")].map((e) =>
      [e.getAttribute("data-from"), e.getAttribute("data-to"), e.getAttribute("data-label")].join(" "),
    );
    expect(links).toContain("PRT-EU-M001 MDT-EU-M001 mandate");
    expect(container.querySelectorAll("polyline")).toHaveLength(3);
    expect(screen.getByText("M-EU-001 portfolio - mandate - MDT-EU-M001")).toBeTruthy();
    expect(fetchSpy).not.toHaveBeenCalled();
    fetchSpy.mockRestore();
  });

  it("says so when no cited fact names an entity", () => {
    render(<GraphTab evidence={evidence()} citations={cite(4)} idPrefix="t2" />);
    expect(screen.getByText("None of the cited facts names an entity, so there is nothing to draw.")).toBeTruthy();
  });
});
