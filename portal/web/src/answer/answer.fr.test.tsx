// The answer view in French (web.md 4.4, branch 56a): the application's own words change with the
// interface language; what comes from the platform (the answer text, the statements, values,
// ids, data products, the model's name) is shown as sent.
import { fireEvent, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { readEvidenceItem, readReceipt, readWithheld, type EvidenceItem, type FiledAnswer } from "../api/content";
import { LangProvider } from "../i18n";
import { render } from "../test/render";
import { ENVELOPE, FACT, QUESTION, RECEIPT } from "../test/fixtures";
import { AnswerText } from "./AnswerText";
import { AnswerView } from "./AnswerView";
import { FactsTab, stoppedText } from "./FactsTab";
import { askAboutQuestion, GraphMarks, GraphTab } from "./GraphTab";
import { modelWords, ReceiptTab } from "./ReceiptTab";
import { buildWords, TimeTab, timePairWords } from "./TimeTab";
import { TurnActions } from "./TurnActions";
import { statusWords } from "./TurnView";
import { WithheldTab } from "./WithheldTab";

const renderFr = (ui: ReactElement) => render(<LangProvider initial="fr">{ui}</LangProvider>);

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

const filed = (state: "verified" | "incomplete" = "verified", dropped = 0): FiledAnswer => ({
  question: QUESTION,
  answer: { text: "Value is 0.42 [1]. The market was calm.", citations: [{ marker: 1, fact_id: FACT.fact_id, verified: true }] },
  evidence: evidence(),
  withheld: readWithheld({ items_outside_view: 117, standing_restriction_notice: false, sources_left_out: [] }),
  receipt: receipt({ evidence_state: state, dropped_items: dropped }),
});

class NoResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

describe("the answer view in French", () => {
  beforeEach(() => {
    vi.stubGlobal("ResizeObserver", NoResizeObserver);
  });

  it("names the tabs, the banner, the regions and the labels in French, and keeps the answer as sent", () => {
    renderFr(<AnswerView filed={filed()} idPrefix="t" />);
    expect(screen.getByText("Éléments de preuve vérifiés")).toBeTruthy();
    expect(screen.queryByText("Evidence verified")).toBeNull();
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent?.replace(/\d+$/, ""));
    expect(tabs).toEqual(["Faits", "Graphe", "Temps", "Masqué", "Reçu"]);
    expect(screen.queryByRole("tab", { name: "Facts" })).toBeNull();
    const answer = screen.getByRole("region", { name: "Réponse" });
    expect(within(answer).getByText("Vrai au 18 déc. 2026")).toBeTruthy();
    expect(within(answer).getByText("Connu au 21 déc. 2026")).toBeTruthy();
    expect(within(answer).getByText("Modèle local Qwen3-4B-Q4_K_M, exécuté dans la cellule EU")).toBeTruthy();
    // the answer text comes from the platform: not translated; the note beside it is
    expect(answer.textContent).toContain("Value is 0.42");
    expect(answer.textContent).toContain("non étayée par un fait cité");
    expect(answer.textContent).not.toContain("not backed by a cited fact");
    const described = (name: string) =>
      document.getElementById(screen.getByRole("tab", { name }).getAttribute("aria-describedby") ?? "")?.textContent;
    expect(described("Faits")).toBe("1 fait");
    expect(described("Masqué")).toBe("117 éléments hors de votre vue");
    expect(screen.getByRole("button", { name: "Fait 1" })).toBeTruthy();
  });

  it("says the evidence is incomplete in French", () => {
    renderFr(<AnswerView filed={filed("incomplete", 2)} idPrefix="t" />);
    expect(
      screen.getByText("Éléments de preuve incomplets : 2 éléments n'ont pas pu être vérifiés et ont été écartés"),
    ).toBeTruthy();
  });

  it("draws the Facts tab's headings and marks in French, and the fact as sent", () => {
    const stopped = { ...ENVELOPE, kind: "traversal", completion: { state: "stopped", reason: "budget", steps_reached: 3 } };
    renderFr(<FactsTab evidence={evidence(stopped)} citations={[{ marker: 1, fact_id: FACT.fact_id, verified: true }]} focusFactId={null} />);
    const heads = screen.getAllByRole("columnheader").map((th) => th.textContent);
    expect(heads).toEqual(["n°", "Énoncé", "Valeurs", "Source", "Validité", "Connu le", "Qualité", "Fraîcheur", "Marques"]);
    const row = within(screen.getByText(FACT.statement).closest("tr") as HTMLElement);
    expect(row.getByText("derived.factor_exposures")).toBeTruthy();
    expect(row.getByText("(propriétaire risk-data)")).toBeTruthy();
    expect(row.getByText("du 18 déc. 2026 à aujourd'hui")).toBeTruthy();
    expect(row.getByText("18 déc. 2026 18:00 UTC")).toBeTruthy();
    expect(row.getByText("à jour")).toBeTruthy();
    expect(row.getByText("vérifié")).toBeTruthy();
    expect(row.getByText("synthétique")).toBeTruthy();
    expect(row.getByText("arrêté au budget, 3 étapes atteintes")).toBeTruthy();
    expect(row.queryByText("fresh")).toBeNull();
    expect(row.queryByText("verified")).toBeNull();
  });

  it("draws the Time, Receipt and Withheld tabs in French", () => {
    const { unmount } = renderFr(<TimeTab evidence={evidence({ ...ENVELOPE, facts: [{ ...FACT, live: true }] })} builds={receipt().builds} />);
    expect(screen.getByText("Vrai au 18 déc. 2026, connu au 21 déc. 2026")).toBeTruthy();
    expect(
      screen.getByText("Vue construite le 21 déc. 2026 08:40 UTC, âge : 35 minutes ; cet agent accepte des vues jusqu'à 7 jours"),
    ).toBeTruthy();
    expect(screen.getByText("Comprend des valeurs en direct")).toBeTruthy();
    unmount();

    const receiptView = renderFr(<ReceiptTab receipt={receipt()} />);
    const text = receiptView.container.textContent ?? "";
    for (const words of ["Référence d'audit", "Modèle", "Mode de plan", "Opérations", "Constructions", "Correspondance"]) {
      expect(text).toContain(words);
    }
    expect(text).toContain("portfolio_factor_exposures, version du modèle de requête 1.0.0");
    expect(text).toContain(RECEIPT.audit_ref);
    expect(text).not.toContain("Audit reference");
    receiptView.unmount();

    renderFr(<WithheldTab withheld={null} />);
    expect(screen.getByText("Rien n'a été signalé comme masqué pour cette réponse.")).toBeTruthy();
  });

  it("draws the Graph tab's legend, details and buttons in French; entity names stay as sent", () => {
    renderFr(<GraphTab evidence={evidence()} citations={[{ marker: 1, fact_id: FACT.fact_id, verified: true }]} onShowFact={() => {}} />);
    expect(screen.getByRole("list", { name: "Légende" })).toBeTruthy();
    const panel = screen.getByRole("complementary", { name: "Nœud choisi" });
    expect(within(panel).getByText("Choisissez un élément dans l'image, ou dans la liste ci-dessus, pour le voir ici.")).toBeTruthy();
    const select = within(panel).getByRole("combobox", { name: "Élément affiché ici" });
    const first = select.querySelectorAll("option")[1]?.getAttribute("value") ?? "";
    fireEvent.change(select, { target: { value: first } });
    expect(within(panel).getByText("Identifiant")).toBeTruthy();
    expect(within(panel).getByText("Cité dans le fait")).toBeTruthy();
    expect(within(panel).getByRole("button", { name: "Voir dans Faits" })).toBeTruthy();
    expect(within(panel).queryByText("Show in Facts")).toBeNull();
    expect(screen.getByRole("list", { name: "L'image sous forme de liste" })).toBeTruthy();
  });

  it("says the marks of a graph answer in French", () => {
    const ev = evidence({
      ...ENVELOPE,
      kind: "traversal",
      facts: [{ ...FACT, marks: ["derived"] }],
      completion: { state: "stopped", reason: "node_cap", steps_reached: 1 },
    });
    const { container } = renderFr(<GraphMarks evidence={ev} />);
    expect(container.textContent).toContain("Dérivé : calculé au moment de la question");
    expect(container.textContent).toContain("Incomplet : arrêté au plafond de nœuds, 1 étape atteinte.");
  });

  it("asks for feedback and offers the pin in French", () => {
    renderFr(<TurnActions turnId="turn_1" />);
    expect(screen.getByRole("button", { name: "Utile" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Pas utile" }));
    const reasons = within(screen.getByRole("list", { name: "Pourquoi n'était-ce pas utile ?" }));
    expect(reasons.getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Erronée",
      "Pas à jour",
      "Il manque une source",
      "Je ne devrais pas pouvoir voir ceci",
    ]);
    expect(screen.getByRole("button", { name: "Épingler" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Helpful" })).toBeNull();
  });

  it("gives the same words outside a component, English by default", () => {
    expect(statusWords("answered", "fr")).toBe("Répondue");
    expect(statusWords("answered")).toBe("Answered");
    expect(statusWords("odd_state", "fr")).toBe("odd_state");
    // sent to the agent, so English in both languages (web.md 4.4)
    expect(askAboutQuestion("M-EU-001 portfolio", "fr")).toBe("What do you know about M-EU-001 portfolio?");
    expect(stoppedText({ reason: "budget", steps: 2 }, "fr")).toBe("arrêté au budget, 2 étapes atteintes");
    expect(timePairWords("2026-12-18", null, "fr")).toBe("Vrai au 18 déc. 2026, connu au -");
    expect(modelWords(receipt({ model: { route: "hosted", engine: "hosted_api", name: "claude", ran_in: "outside", plan_mode: "guided" } }).model, "fr")).toBe(
      "Modèle hébergé claude, exécuté hors de la cellule",
    );
    expect(buildWords(receipt().builds[0])).toBe(
      "View built 21 Dec 2026 08:40 UTC, 35 minutes old; this agent accepts views up to 7 days old",
    );
  });

  it("stays in English outside a LangProvider", () => {
    render(<AnswerText text="The market was calm." citations={[]} onMarker={() => {}} />);
    expect(screen.getByText(/not backed by a cited fact/)).toBeTruthy();
  });
});
