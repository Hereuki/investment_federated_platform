// The main screens and the shared components in French (web.md 4.4, branch 56a): the whole
// application inside a French LangProvider against a mocked portal, as in screens.test.tsx. The
// application's own words are French; what the platform sends (titles, context labels, agent
// names) is shown as sent; no English word of the screen is left.
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render as rtlRender, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { ErrorBoundary } from "../components/ErrorBoundary";
import { RefusalPanel } from "../components/RefusalPanel";
import { LangProvider } from "../i18n";
import { MemoryProvider } from "../state/memory";
import { makeQueryClient } from "../state/queryClient";
import { fail, mockApi, ok } from "../test/fakes";
import { CONTEXTS, contextsWith, conversation, CONVERSATION_ID, ME_EU, SUGGESTIONS, TURN_CREATED } from "../test/fixtures";
import { render } from "../test/render";
import { progressLine } from "../text/status";
import { PortalTheme } from "../theme/PortalTheme";

const SIGNED_IN = {
  "GET /api/v1/me": ok(ME_EU),
  "GET /api/v1/contexts": ok(CONTEXTS),
  "GET /api/v1/contexts/eu-m001/suggestions": ok(SUGGESTIONS),
};
const list = (...items: unknown[]) => ok({ items, next_cursor: null });
const SUMMARY = {
  conversation_id: CONVERSATION_ID,
  title: TURN_CREATED.title,
  context_id: "eu-m001",
  agent: "risk",
  time: { mode: "latest" },
  turn_count: 2,
  created_at: "2026-12-21T09:14:40Z",
  last_turn_at: "2026-12-21T09:31:12Z",
  archived: false,
};

/** renderApp of test/fakes.tsx, inside a French LangProvider. */
function renderAppFr(path: string) {
  const client = makeQueryClient();
  return rtlRender(
    <LangProvider initial="fr">
      <PortalTheme scheme="light" test>
        <QueryClientProvider client={client}>
          <MemoryRouter initialEntries={[path]}>
            <MemoryProvider>
              <App />
            </MemoryProvider>
          </MemoryRouter>
        </QueryClientProvider>
      </PortalTheme>
    </LangProvider>,
  );
}

afterEach(() => {
  document.documentElement.lang = "";
});

describe("the context picker in French (5.2)", () => {
  it("asks where the person works, marks the last used and shows the labels as sent", async () => {
    mockApi(SIGNED_IN);
    renderAppFr("/contexts");
    expect(await screen.findByText("Où travaillez-vous ?")).toBeTruthy();
    expect(screen.getByText("Choisissez un contexte de travail. Chaque question est vérifiée par rapport à celui-ci.")).toBeTruthy();
    expect(screen.getAllByText("utilisé en dernier")).toHaveLength(1);
    expect(screen.getByRole("button", { name: /^Mandate M-EU-001 \(EU\)utilisé en dernier/ })).toBeTruthy();
    expect(screen.queryByText("Where are you working?")).toBeNull();
    expect(screen.queryByText("last used")).toBeNull();
  });

  it("an empty list says so in French", async () => {
    mockApi({ ...SIGNED_IN, "GET /api/v1/contexts": ok({ items: [], next_cursor: null }) });
    renderAppFr("/contexts");
    expect(
      await screen.findByText(
        "Vous n'avez aucun contexte de travail dans la cellule EU. Vos habilitations sont gérées dans le service de connexion.",
      ),
    ).toBeTruthy();
  });
});

describe("Ask in French (5.3, section 7)", () => {
  async function openAsk() {
    renderAppFr("/ask");
    return (await screen.findByRole("textbox", { name: "Votre question" })) as HTMLTextAreaElement;
  }

  it("shows the chips, the model route line and Send in French", async () => {
    mockApi(SIGNED_IN);
    await openAsk();
    expect(screen.getByRole("heading", { name: "Poser une question" })).toBeTruthy();
    expect((screen.getByRole("combobox", { name: "Agent" }) as HTMLSelectElement).selectedOptions[0].textContent).toBe("Automatique");
    expect((screen.getByRole("combobox", { name: "Période" }) as HTMLSelectElement).selectedOptions[0].textContent).toBe(
      "Le plus récent",
    );
    expect(
      screen.getByText("Votre question recevra une réponse du modèle local, dans la cellule EU. Rien ne sort de la cellule."),
    ).toBeTruthy();
    expect((screen.getByRole("button", { name: "Envoyer" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText("Laisser la plateforme choisir l'agent")).toBeTruthy();
    expect(await screen.findByRole("heading", { name: "Questions suggérées" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Récent avec cet agent" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Comment fonctionnent les réponses" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Voir toutes les conversations" })).toBeTruthy();
    // the suggested questions come from the platform and are shown as sent
    expect(screen.getByRole("button", { name: SUGGESTIONS.items[0].question })).toBeTruthy();
    for (const english of ["Send", "Your question", "Suggested questions", "How answers work", "Latest", "Automatic"]) {
      expect(screen.queryByText(english)).toBeNull();
    }
    expect(screen.queryByText(/Your question will be answered/)).toBeNull();
  });

  it("names the hosted model and the absence of a model in French", async () => {
    mockApi({ ...SIGNED_IN, "GET /api/v1/contexts": ok(contextsWith("none", null)) });
    await openAsk();
    expect(screen.getByText("Aucun modèle de langage n'est autorisé ici pour ces données. Une question serait refusée.")).toBeTruthy();
  });

  it("checks the dates in French", async () => {
    mockApi(SIGNED_IN);
    const box = await openAsk();
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.change(screen.getByRole("combobox", { name: "Période" }), { target: { value: "fixed" } });
    fireEvent.change(screen.getByLabelText("Valable au"), { target: { value: "2999-01-01" } });
    fireEvent.change(screen.getByLabelText("Connu au"), { target: { value: "2999-01-01" } });
    expect(screen.getByText("Une date ne peut pas être dans le futur.")).toBeTruthy();
    expect(screen.queryByText("A date cannot be in the future.")).toBeNull();
  });

  it("shows a refusal with its French title, sentence, reference and action", async () => {
    mockApi({ ...SIGNED_IN, "POST /api/v1/turns": fail(409, "no_agent_for_context", "No.", "evt_0123") });
    const box = await openAsk();
    fireEvent.change(box, { target: { value: "q" } });
    fireEvent.click(screen.getByRole("button", { name: "Envoyer" }));
    const notice = await screen.findByRole("alert");
    expect(within(notice).getByText("Aucun agent que vous pouvez utiliser n'a de vue pour ce contexte.")).toBeTruthy();
    expect(within(notice).getByText("Non autorisé ici")).toBeTruthy();
    expect(notice.querySelector(".refusal-ref")?.textContent).toContain("Référence : evt_0123");
    expect(within(notice).getByRole("button", { name: "Copier evt_0123" })).toBeTruthy();
    expect(within(notice).getByRole("button", { name: "Choisir un autre contexte" })).toBeTruthy();
    expect(screen.queryByText("No agent you may use has a view for this context.")).toBeNull();
    expect(screen.queryByText("Not allowed here")).toBeNull();
  });
});

describe("a conversation in French (5.4)", () => {
  it("shows the header, the time pair, the follow-up box and its route line in French", async () => {
    mockApi({
      ...SIGNED_IN,
      [`GET /api/v1/conversations/${CONVERSATION_ID}`]: ok({
        ...conversation("answered"),
        time: { mode: "fixed", as_of: "2026-06-30", known_at: "2026-07-15T23:59:59Z" },
        turns: [],
      }),
    });
    renderAppFr(`/c/${CONVERSATION_ID}`);
    expect(await screen.findByRole("heading", { name: TURN_CREATED.title })).toBeTruthy();
    expect(screen.getByText("Valable au 30 juin 2026, connu au 15 juil. 2026")).toBeTruthy();
    expect(screen.getByText("Cette conversation n'a pas encore de question.")).toBeTruthy();
    expect(screen.getByRole("textbox", { name: "Poser une question de suivi" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Poser une question dans un autre contexte ou pour une autre date" })).toBeTruthy();
    await waitFor(() =>
      expect(
        screen.getByText("Votre question recevra une réponse du modèle local, dans la cellule EU. Rien ne sort de la cellule."),
      ).toBeTruthy(),
    );
    expect(screen.queryByText("Ask a follow-up question")).toBeNull();
  });
});

describe("History and Library in French (5.6)", () => {
  it("lists the conversations with French words and French dates; the titles stay as sent", async () => {
    mockApi({ ...SIGNED_IN, "GET /api/v1/conversations?archived=false": list(SUMMARY) });
    renderAppFr("/history");
    expect(await screen.findByRole("link", { name: TURN_CREATED.title })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Historique", level: 1 })).toBeTruthy();
    expect(screen.getByText("dernière question le 21 déc. 2026")).toBeTruthy();
    expect(screen.getByText("2 questions")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Archiver" })).toBeTruthy();
    expect(screen.getByLabelText("Afficher les archives")).toBeTruthy();
    expect(screen.queryByText(/last question/)).toBeNull();
  });

  it("an empty Library says so in French", async () => {
    mockApi({ ...SIGNED_IN, "GET /api/v1/library/pins": list() });
    renderAppFr("/library");
    expect(
      await screen.findByText(
        "Vous n'avez encore épinglé aucune réponse. Utilisez « Épingler » sous une réponse pour la garder ici.",
      ),
    ).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Bibliothèque", level: 1 })).toBeTruthy();
  });
});

describe("the fixed pages in French (5.7)", () => {
  it("Help explains an answer in French", async () => {
    mockApi(SIGNED_IN);
    renderAppFr("/help");
    expect(await screen.findByRole("heading", { name: "Comment lire une réponse" })).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Pourquoi une question peut être refusée" })).toBeTruthy();
    expect(screen.queryByText("How to read an answer")).toBeNull();
  });

  it("an unknown address says so in French", async () => {
    mockApi(SIGNED_IN);
    renderAppFr("/no/such/page");
    expect(await screen.findByText("Cette page n'existe pas")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Aller à « Poser une question »" })).toBeTruthy();
  });
});

describe("the shared components and lines in French", () => {
  it("the refusal notice: the platform's own sentence for an unknown code, with the code", () => {
    render(
      <LangProvider initial="fr">
        <RefusalPanel code="something_new" message="A new refusal." auditRef={null} />
      </LangProvider>,
    );
    expect(screen.getByText("A new refusal. (code : something_new)")).toBeTruthy();
    expect(screen.getByText("Cela n'a pas pu être fait")).toBeTruthy();
  });

  it("a script error offers Reload in French", () => {
    const Broken = () => {
      throw new Error("broken");
    };
    const quiet = console.error;
    console.error = () => {};
    try {
      render(
        <LangProvider initial="fr">
          <ErrorBoundary>
            <Broken />
          </ErrorBoundary>
        </LangProvider>,
      );
    } finally {
      console.error = quiet;
    }
    expect(screen.getByText("Une erreur s'est produite sur cet écran")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Recharger" })).toBeTruthy();
  });

  it("the progress lines of a turn are in French", () => {
    // drawn by src/answer/TurnView.tsx from text/status.ts, with the language in use
    expect(progressLine("checking_access", null, "fr")).toBe("Vérification de vos accès...");
    expect(progressLine("access_confirmed", { label: "Mandate M-EU-001 (EU)" }, "fr")).toBe(
      "Accès confirmé pour Mandate M-EU-001 (EU).",
    );
    expect(progressLine("filing_answer", null, "fr")).toBe("Vérification des preuves et enregistrement de la réponse...");
  });
});
