// Branch 56b (docs/contracts/query-plans.md 7; web.md 5.8): an answer built from a query plan says
// so above its facts, in English or French, shows the plan, and marks each fact "plan". An answer
// of approved queries shows neither. WEB-31.
import { screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { describe, expect, it } from "vitest";
import { readEvidenceItem, type EvidenceItem } from "../api/content";
import { LangProvider } from "../i18n";
import { render } from "../test/render";
import { ENVELOPE, FACT } from "../test/fixtures";
import { FactsTab } from "./FactsTab";

const CANONICAL = {
  version: 1,
  start: { class: "Issuer", where: [] },
  follow: [],
  return: "last",
  properties: [[0, "countryCode"]],
  count: false,
  group_by: null,
  sort: null,
  limit: 50,
};

const PLAN_ENVELOPE = {
  ...ENVELOPE,
  operation: {
    contract: "research",
    name: "query_plan",
    template_version: "plan-1",
    surface: "mcp",
    plan: { sha256: "sha256:ab12", canonical: CANONICAL },
  },
  facts: [{ ...FACT, statement: "Northwind Energy SE (Issuer); countryCode DE.", marks: ["plan"] }],
};

const evidence = (envelope: unknown): EvidenceItem[] => {
  const item = readEvidenceItem({ verified: true, envelope });
  if (!item) throw new Error("bad fixture");
  return [item];
};

const cited = [{ marker: 1, fact_id: FACT.fact_id, verified: true }];
const renderIn = (lang: "en" | "fr", ui: ReactElement) => render(<LangProvider initial={lang}>{ui}</LangProvider>);

describe("an answer built from a query plan (WEB-31)", () => {
  it("reads the plan of the envelope and the mark of its facts", () => {
    const [item] = evidence(PLAN_ENVELOPE);
    expect(item.envelope.plan).toBe(JSON.stringify(CANONICAL, null, 2));
    expect(item.envelope.facts[0].marks).toEqual(["plan"]);
  });

  it("says, in English, that it was built for the question, and shows the plan", () => {
    renderIn("en", <FactsTab evidence={evidence(PLAN_ENVELOPE)} citations={cited} focusFactId={null} />);
    expect(screen.getByText("Built for this question, not a reviewed query.")).toBeTruthy();
    expect(screen.getByText("The plan")).toBeTruthy();
    expect(screen.getByText(/"class": "Issuer"/)).toBeTruthy();
    expect(screen.getByText("plan")).toBeTruthy();
  });

  it("says it in French", () => {
    renderIn("fr", <FactsTab evidence={evidence(PLAN_ENVELOPE)} citations={cited} focusFactId={null} />);
    expect(screen.getByText("Construit pour cette question, pas une requête revue.")).toBeTruthy();
    expect(screen.getByText("Le plan")).toBeTruthy();
  });

  it("shows nothing of the kind for an answer of approved queries", () => {
    renderIn("en", <FactsTab evidence={evidence(ENVELOPE)} citations={cited} focusFactId={null} />);
    expect(screen.queryByText("Built for this question, not a reviewed query.")).toBeNull();
    const [item] = evidence(ENVELOPE);
    expect(item.envelope.plan).toBeNull();
  });

  it("drops a mark it does not know", () => {
    const [item] = evidence({ ...PLAN_ENVELOPE, facts: [{ ...FACT, marks: ["plan", "invented"] }] });
    expect(item.envelope.facts[0].marks).toEqual(["plan"]);
  });
});
