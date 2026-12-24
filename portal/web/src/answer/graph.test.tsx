// The Graph tab (web.md 5.4, WEB-24 at L1): nodes and links only from the cited facts of the
// answer, by the rule of web.md; drawn with React Flow, laid out with elkjs; nothing fetched.
import { fireEvent, screen, within } from "@testing-library/react";
import { render } from "../test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { readEvidenceItem, type Citation, type EvidenceItem } from "../api/content";
import { CONTEXTS, ENVELOPE, FACT } from "../test/fixtures";
import { kindOf } from "../theme/palette";
import { graphOf, ID_SHAPE, nodeDetails, nodeKind, shortLabel } from "./graph";
import { layout } from "./GraphCanvas";
import { askAboutQuestion, GraphTab, NOTHING_CHOSEN } from "./GraphTab";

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

    expect(shortLabel("Aurora Global Equity Fund / Cobalt Semiconductors Inc ordinary shares")).toBe(
      "Aurora Global Equity Fund / Cob\u2026",
    );
    expect(shortLabel("M-EU-001 portfolio")).toBe("M-EU-001 portfolio");
  });
});

// What React Flow needs from a browser and jsdom lacks.
class NoResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
class Matrix {
  m22: number;
  constructor(transform?: string) {
    const scale = /scale\(([\d.]+)\)/.exec(transform ?? "");
    this.m22 = scale ? Number(scale[1]) : 1;
  }
}

describe("the Graph tab", () => {
  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", NoResizeObserver);
    vi.stubGlobal("DOMMatrixReadOnly", Matrix);
    // The size of a link's label, which jsdom cannot measure.
    if (!("getBBox" in SVGElement.prototype)) {
      Object.defineProperty(SVGElement.prototype, "getBBox", {
        configurable: true,
        value: () => ({ x: 0, y: 0, width: 40, height: 12 }),
      });
    }
  });

  it("places every node with elkjs and links them from subject to value", async () => {
    const laid = await layout(graphOf(evidence(), cite(1, 2)));
    expect(laid.nodes.map((n) => n.id).sort()).toEqual(["FAC-VALUE", "FEX-PRT-EU-M001-FAC-VALUE", "MDT-EU-M001", "PRT-EU-M001"].sort());
    const x = Object.fromEntries(laid.nodes.map((n) => [n.id, n.position.x]));
    expect(x["FEX-PRT-EU-M001-FAC-VALUE"]).toBeLessThan(x["PRT-EU-M001"]);
    expect(x["PRT-EU-M001"]).toBeLessThan(x["MDT-EU-M001"]);
    expect(laid.edges.map((e) => [e.source, e.target, e.data?.label])).toContainEqual(["PRT-EU-M001", "MDT-EU-M001", "mandate"]);
  });

  it("draws the picture with React Flow, each node and link marked with its ids; it fetches nothing", { timeout: 20_000 }, async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch");
    const { container } = render(<GraphTab evidence={evidence()} citations={cite(1, 2)} />);
    // The chunk (React Flow and elkjs) is loaded and laid out on first use: allow it time.
    await screen.findByRole("figure", { name: /^Picture of the cited facts: 4 things and 3 links/ }, { timeout: 15_000 });
    await vi.waitFor(() => expect(container.querySelectorAll("[data-node-id]")).toHaveLength(4), { timeout: 5_000 });
    expect(container.querySelector(".react-flow")).not.toBeNull();
    const nodes = [...container.querySelectorAll("[data-node-id]")].map((e) => e.getAttribute("data-node-id"));
    expect(nodes.sort()).toEqual(["FAC-VALUE", "FEX-PRT-EU-M001-FAC-VALUE", "MDT-EU-M001", "PRT-EU-M001"].sort());
    // branch 38: the kind's name above the label, the kind's colour and shape
    const portfolio = container.querySelector<HTMLElement>('[data-node-id="PRT-EU-M001"]');
    expect(portfolio?.querySelector(".graph-node-label")?.textContent).toBe("M-EU-001 portfolio");
    expect(portfolio?.querySelector(".graph-node-kind")?.textContent).toBe("Portfolio");
    expect([portfolio?.dataset.kind, portfolio?.dataset.shape]).toEqual(["portfolio", "box"]);
    expect(portfolio?.style.getPropertyValue("--node-colour")).toBe("var(--ifp-node-portfolio-colour)");
    const factor = container.querySelector<HTMLElement>('[data-node-id="FAC-VALUE"]');
    expect([factor?.dataset.kind, factor?.dataset.shape]).toEqual(["factor", "pill"]);
    await vi.waitFor(() => expect(container.querySelectorAll("[data-from]")).toHaveLength(3), { timeout: 5_000 });
    const links = [...container.querySelectorAll("[data-from]")].map((e) =>
      [e.getAttribute("data-from"), e.getAttribute("data-to"), e.getAttribute("data-label")].join(" "),
    );
    expect(links.sort()).toEqual([
      "FEX-PRT-EU-M001-FAC-VALUE FAC-VALUE factor",
      "FEX-PRT-EU-M001-FAC-VALUE PRT-EU-M001 portfolio",
      "PRT-EU-M001 MDT-EU-M001 mandate",
    ]);
    expect(screen.getByRole("button", { name: /zoom in/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: /zoom out/i })).toBeTruthy();
    expect(screen.getByRole("button", { name: /fit view/i })).toBeTruthy();
    expect(screen.getByText("M-EU-001 portfolio - mandate - MDT-EU-M001")).toBeTruthy();
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("says so when no cited fact names an entity", () => {
    render(<GraphTab evidence={evidence()} citations={cite(4)} />);
    expect(screen.getByText("None of the cited facts names an entity, so there is nothing to draw.")).toBeTruthy();
  });
});

describe("node kinds, the legend and the details panel (branch 38)", () => {
  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", NoResizeObserver);
    vi.stubGlobal("DOMMatrixReadOnly", Matrix);
  });

  it("gives each node a kind from its class, or from its id's prefix when it is only a value", () => {
    expect(kindOf("ifp:Portfolio")).toBe("portfolio");
    expect(kindOf("ifp:Mandate")).toBe("mandate");
    expect(kindOf("ifp:Fund")).toBe("fund");
    expect(kindOf("ifp:Holding")).toBe("holding");
    expect(kindOf("ifp:Issuer")).toBe("issuer");
    expect(kindOf("ifp:RiskFactor")).toBe("factor");
    expect(kindOf("ifp:FactorExposure")).toBe("factor");
    expect(kindOf("ifp:Regulation")).toBe("regulation");
    expect(kindOf("ifp:Unheard")).toBe("other");
    expect(kindOf(null)).toBe("other");
    const node = (id: string, cls: string | null = null) => nodeKind({ id, label: id, cls });
    expect([node("MDT-EU-M001"), node("FAC-VALUE"), node("FND-EU-0001"), node("ISS-GL-0042"), node("XYZ-1")]).toEqual([
      "mandate",
      "factor",
      "fund",
      "issuer",
      "other",
    ]);
    // the class wins over the prefix
    expect(node("FND-EU-0001", "ifp:Issuer")).toBe("issuer");
  });

  it("the legend lists the kinds drawn, once each, with their shape", () => {
    render(<GraphTab evidence={evidence()} citations={cite(1, 2)} />);
    const legend = screen.getByRole("list", { name: "Legend" });
    const items = within(legend).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(["Factor", "Portfolio", "Mandate"]);
    expect(items.map((li) => li.querySelector(".graph-swatch")?.getAttribute("data-shape"))).toEqual(["pill", "box", "box"]);
  });

  it("the details panel shows the chosen node: kind, label, id, citing facts, links, source", () => {
    const g = graphOf(evidence(), cite(1, 2));
    const d = nodeDetails(g, evidence(), cite(1, 2), "PRT-EU-M001");
    expect(d.markers).toEqual([1, 2]);
    expect(d.firstFactId).toBe(FACT.fact_id);
    expect(d.sources).toEqual(["derived.factor_exposures"]);

    render(<GraphTab evidence={evidence()} citations={cite(1, 2)} />);
    const panel = screen.getByRole("complementary", { name: "Selected node" });
    expect(within(panel).getByText(NOTHING_CHOSEN)).toBeTruthy();
    fireEvent.change(within(panel).getByRole("combobox", { name: "Thing shown here" }), { target: { value: "PRT-EU-M001" } });
    expect(within(panel).getByRole("heading", { name: "M-EU-001 portfolio" })).toBeTruthy();
    expect(within(panel).getByText("Portfolio")).toBeTruthy();
    expect(within(panel).getByText("PRT-EU-M001")).toBeTruthy();
    expect(within(panel).getByText("1, 2")).toBeTruthy();
    expect(within(panel).getByText("mandate").nextElementSibling?.textContent).toBe("MDT-EU-M001");
    expect(within(panel).getByText("portfolio of").nextElementSibling?.textContent).toBe("PRT-EU-M001 / Value");
    expect(within(panel).getByText("derived.factor_exposures")).toBeTruthy();
    // no callbacks: neither button is offered
    expect(within(panel).queryByRole("button")).toBeNull();
  });

  it('"Show in Facts" opens the first citing fact; "Ask the <agent> about it" names the agent for the kind', () => {
    const onShowFact = vi.fn<(factId: string | null) => void>();
    const onAskAbout = vi.fn<(agent: string, question: string) => void>();
    const twoAgents = { ...CONTEXTS.items[0], agents: [...CONTEXTS.items[0].agents, ...CONTEXTS.items[1].agents] };
    render(
      <GraphTab
        evidence={evidence()}
        citations={cite(1, 2)}
        agent="research"
        context={twoAgents}
        onShowFact={onShowFact}
        onAskAbout={onAskAbout}
      />,
    );
    const panel = screen.getByRole("complementary", { name: "Selected node" });
    const choose = (id: string) =>
      fireEvent.change(within(panel).getByRole("combobox", { name: "Thing shown here" }), { target: { value: id } });
    choose("PRT-EU-M001");
    fireEvent.click(within(panel).getByRole("button", { name: "Show in Facts" }));
    expect(onShowFact).toHaveBeenCalledWith(FACT.fact_id);
    // a portfolio: the Risk agent, which this context offers
    fireEvent.click(within(panel).getByRole("button", { name: "Ask the Risk agent about it" }));
    expect(onAskAbout).toHaveBeenCalledWith("risk", askAboutQuestion("M-EU-001 portfolio"));
    expect(askAboutQuestion("M-EU-001 portfolio")).toBe("What do you know about M-EU-001 portfolio?");
    // a mandate: the Client agent, which this context does not offer: the answering agent instead
    choose("MDT-EU-M001");
    expect(within(panel).getByRole("button", { name: "Ask the Research agent about it" })).toBeTruthy();
  });
});
