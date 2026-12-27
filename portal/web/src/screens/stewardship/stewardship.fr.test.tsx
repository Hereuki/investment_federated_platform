// The steward and oversight areas in French (web.md 4.4): the application's own words change, the
// platform's values (ids, codes, entity names, audit references) are shown as sent. Rendered as the
// whole application against a mocked portal, as in stewardship.test.tsx, inside a French LangProvider.
import { QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { App } from "../../App";
import type { Me } from "../../api/generated/model";
import { LangProvider } from "../../i18n";
import { MemoryProvider } from "../../state/memory";
import { makeQueryClient } from "../../state/queryClient";
import { created, mockApi, ok } from "../../test/fakes";
import { CONTEXTS, ME_EU } from "../../test/fixtures";
import { PortalTheme } from "../../theme/PortalTheme";
import { SECOND_PERSON } from "./Oversight";

const STELLA_SUB = "2c4e6a8b-0d1f-4a3c-8e5b-7d9f1a3c5e70";
const CARL_SUB = "9e8d7c6b-5a4f-4e3d-8c2b-1a0f9e8d7c60";
const CORA_SUB = "5b4a3c2d-1e0f-4a9b-8c7d-6e5f4a3b2c1d";
const ME_STELLA: Me = {
  ...ME_EU,
  user: { sub: STELLA_SUB, username: "stella.steward", display_name: "Stella Steward", job_roles: ["data-steward"] },
  areas: { steward: true, oversight: false },
};
const ME_CARL: Me = {
  ...ME_EU,
  user: { sub: CARL_SUB, username: "carl.compliance", display_name: "Carl Compliance", job_roles: ["compliance-officer"] },
  areas: { steward: true, oversight: true },
};
const APPROVAL_ID = "apr_7c6b5a4f3e2d1c0b9a8f7e6d5c4b3a29";
const LATER = new Date(Date.now() + 25 * 60 * 1000).toISOString().replace(/\.\d+Z$/, "Z");

const approval = (changes: Record<string, unknown> = {}) => ({
  approval_id: APPROVAL_ID, kind: "all_walls_session", cell: "eu", status: "pending", requested_by: STELLA_SUB,
  requested_at: "2026-12-21T10:02:11Z", request_auth_time: "2026-12-21T09:58:40Z", target: {},
  reason_code: "investigation", decided_by: null, decided_at: null, decision_auth_time: null, valid_until: null,
  used_at: null, ...changes,
});

const base = (me: Me) => ({ "GET /api/v1/me": ok(me), "GET /api/v1/contexts": ok(CONTEXTS) });

const CONSOLE = {
  "GET /api/v1/steward/console/operations": ok({ items: [], next_cursor: null }),
};

/** renderApp of test/fakes, in French. */
function renderAppFr(path: string) {
  return render(
    <LangProvider initial="fr">
      <PortalTheme scheme="light" test>
        <QueryClientProvider client={makeQueryClient()}>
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

describe("the steward area in French (5.8)", () => {
  it("the index and the screen menu", async () => {
    mockApi(base(ME_STELLA));
    renderAppFr("/steward");
    expect(await screen.findByText("Choisissez un écran ci-dessus. Tous les écrans sont en lecture seule.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Espace steward" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Console de requêtes" })).toBeTruthy();
    expect(screen.getByRole("link", { name: "Mes demandes" })).toBeTruthy();
    expect(screen.queryByText("Steward area")).toBeNull();
    expect(screen.queryByText("Choose a screen above. Every screen is read-only.")).toBeNull();
  });

  it("a table: French headings and words, the platform's values as sent", async () => {
    mockApi({
      ...base(ME_STELLA),
      "GET /api/v1/steward/data-products?limit=200": ok({ items: [{ product_id: "alternative.esg_scores", owner: "alternative-data", contract_version: "1.0.0", quality: { score: "0.950", target: "0.980", below_target: true }, freshness: { freshness_ok: true, last_loaded_at: null } }], next_cursor: null }),
    });
    renderAppFr("/steward/data-products");
    expect(await screen.findByText("0.950 (cible 0.980)")).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Qualité" })).toBeTruthy();
    expect(screen.getByRole("columnheader", { name: "Fraîcheur" })).toBeTruthy();
    expect(screen.getByText("à jour")).toBeTruthy();
    expect(screen.getByText("alternative.esg_scores")).toBeTruthy();
    expect(screen.getByRole("table", { name: "Produits de données" })).toBeTruthy();
    expect(screen.queryByText("0.950 (target 0.980)")).toBeNull();
    expect(screen.queryByText("Quality")).toBeNull();
    expect(screen.queryByText("fresh")).toBeNull();
  });

  it("the feedback queue's note", async () => {
    mockApi({ ...base(ME_STELLA), "GET /api/v1/steward/feedback?limit=100": ok({ items: [], next_cursor: null }) });
    renderAppFr("/steward/feedback");
    expect(await screen.findByText("Notes et catégories uniquement : le retour d'une personne ne contient aucun texte.")).toBeTruthy();
    expect(await screen.findByText("Aucun retour pour l'instant.")).toBeTruthy();
    expect(screen.queryByText("Ratings and categories only: a person's feedback has no text.")).toBeNull();
  });

  it("the console without an approved window asks for a second person", async () => {
    mockApi({
      ...base(ME_STELLA), ...CONSOLE,
      "GET /api/v1/oversight/approvals?kind=all_walls_session": ok({ items: [approval()], next_cursor: null }),
    });
    renderAppFr("/steward/console");
    expect(await screen.findByText(/Requête Cypher en lecture seule sur une copie des registres/)).toBeTruthy();
    fireEvent.click(await screen.findByRole("checkbox", { name: "Toutes barrières" }));
    expect(await screen.findByText(/exige une demande approuvée par un responsable conformité, une seconde personne/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "Demander un accès toutes barrières" }).getAttribute("href")).toBe("/steward/approvals");
    expect((screen.getByRole("button", { name: "Exécuter" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByLabelText("Requête")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Run" })).toBeNull();
    expect(screen.queryByText(/All walls needs a request/)).toBeNull();
  });

  it("the console with an approved window counts down in French", async () => {
    mockApi({
      ...base(ME_STELLA), ...CONSOLE,
      "GET /api/v1/oversight/approvals?kind=all_walls_session": ok({
        items: [approval({ status: "approved", decided_by: CARL_SUB, valid_until: LATER })], next_cursor: null,
      }),
    });
    renderAppFr("/steward/console");
    fireEvent.click(await screen.findByRole("checkbox", { name: "Toutes barrières" }));
    expect((await screen.findByRole("timer")).textContent).toMatch(/^Temps restant : 2[45]:\d\d$/);
    expect(screen.getByLabelText("Demande approuvée")).toBeTruthy();
  });

  it("My requests: the reason list, the status and the cancel button", async () => {
    let listed = [approval()];
    mockApi({
      ...base(ME_STELLA),
      "GET /api/v1/oversight/approvals": () => ok({ items: listed, next_cursor: null }),
      "POST /api/v1/oversight/approvals": () => created(listed[0]),
      [`POST /api/v1/oversight/approvals/${APPROVAL_ID}/cancel`]: () => {
        listed = [approval({ status: "cancelled" })];
        return ok(listed[0]);
      },
    });
    renderAppFr("/steward/approvals");
    expect(await screen.findByText("Un responsable conformité doit approuver chaque demande. Une approbation dure 30 minutes.")).toBeTruthy();
    expect(await screen.findByText("En attente d'une seconde personne")).toBeTruthy();
    expect(screen.getByRole("cell", { name: "Accès toutes barrières" })).toBeTruthy();
    expect(screen.getByRole("cell", { name: "Enquête" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Demander un accès toutes barrières" }));
    expect(screen.getByLabelText("Motif")).toBeTruthy();
    expect(screen.getByRole("option", { name: "Information privilégiée" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Envoyer la demande" })).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Annuler" }));
    expect(await screen.findByText("Annulée")).toBeTruthy();
    expect(screen.queryByText("Waiting for a second person")).toBeNull();
    expect(screen.queryByRole("button", { name: "Cancel" })).toBeNull();
  });
});

describe("the oversight area in French (5.9)", () => {
  it("approval requests: the second-person rule, Approve and Refuse, the execution in words", async () => {
    const mine = approval({ approval_id: "apr_" + "a".repeat(32), kind: "restriction_add", requested_by: CARL_SUB, target: { entities: [{ class: "ifp:Issuer", id: "ISS-GL-0042" }] } });
    const coras = approval({ approval_id: "apr_" + "b".repeat(32), kind: "restriction_add", requested_by: CORA_SUB, target: { entities: [{ class: "ifp:Issuer", id: "ISS-GL-0007" }] } });
    let items = [mine, coras];
    mockApi({
      ...base(ME_CARL),
      "GET /api/v1/oversight/approvals?limit=200": () => ok({ items, next_cursor: null }),
      [`POST /api/v1/oversight/approvals/${coras.approval_id}/decision`]: () => {
        items = [mine, { ...coras, status: "used" }];
        return ok({ approval: { ...coras, status: "used" }, execution: { state: "done", code: null, restriction_id: "rst_" + "9".repeat(32), audit_ref: "evt_" + "9".repeat(32) } });
      },
    });
    renderAppFr("/oversight/approvals");
    expect(await screen.findByText("Une seconde personne doit décider ; vous ne pouvez pas décider de votre propre demande.")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Demandes d'approbation" })).toBeTruthy();
    expect(await screen.findAllByRole("button", { name: "Approuver" })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Refuser" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Annuler" })).toHaveLength(1);
    expect(screen.getByText("ifp:Issuer ISS-GL-0007")).toBeTruthy();
    expect(screen.getByText("2026-12-21 10:02:11 UTC (la mienne)")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Approuver" }));
    expect(await screen.findByText("Effectuée")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Demander l'effacement pour une personne concernée" })).toBeTruthy();
    expect(screen.queryByText(SECOND_PERSON)).toBeNull();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    expect(screen.queryByText("Done")).toBeNull();
  });

  it("restrictions: Lift, the reason in French, and the request to lift", async () => {
    mockApi({
      ...base(ME_CARL),
      "GET /api/v1/oversight/restrictions?state=active": ok({
        items: [{ restriction_id: "rst_" + "3".repeat(32), entities: [{ class: "ifp:Issuer", id: "ISS-GL-0042" }], reason_code: "inside_information", added_at: "2026-12-21T10:05:49Z", removed_at: null }],
        next_cursor: null, last_restriction_change_at: "2026-12-21T10:05:49Z",
      }),
      [`DELETE /api/v1/oversight/restrictions/rst_${"3".repeat(32)}?reason_code=correction`]: created(approval({ kind: "restriction_remove" })),
    });
    renderAppFr("/oversight/restrictions");
    expect(await screen.findByRole("cell", { name: "Information privilégiée" })).toBeTruthy();
    expect(screen.getByText(/« Ajouter » et « Lever » lancent chacun une demande d'approbation./)).toBeTruthy();
    expect(screen.getByRole("checkbox", { name: "Afficher aussi les restrictions levées" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Demander l'ajout" })).toBeTruthy();
    expect(screen.getAllByLabelText("Identifiant")).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Lever" }));
    fireEvent.click(screen.getByRole("button", { name: "Demander la levée" }));
    expect(await screen.findByText(/La restriction reste en vigueur jusqu'à ce qu'un second responsable conformité l'approuve./)).toBeTruthy();
    expect(screen.getByText("ifp:Issuer ISS-GL-0042")).toBeTruthy();
    expect(screen.queryByText("Inside information")).toBeNull();
    expect(screen.queryByRole("button", { name: "Ask to add" })).toBeNull();
  });

  it("the audit look-up: French labels, the event as sent", async () => {
    const ref = "evt_" + "5".repeat(32);
    mockApi({
      ...base(ME_CARL),
      [`GET /api/v1/oversight/audit/${ref}`]: ok({ event_id: ref, event_type: "restriction.added", event_time: "2026-12-21T10:05:49Z", actor: "person:" + CARL_SUB, outcome: "ok", reason_code: null }),
    });
    renderAppFr("/oversight/audit");
    fireEvent.change(await screen.findByLabelText("Référence (evt_...)"), { target: { value: ref } });
    fireEvent.click(screen.getByRole("button", { name: "Rechercher" }));
    expect(await screen.findByText("restriction.added")).toBeTruthy();
    expect(screen.getByText("Acteur")).toBeTruthy();
    expect(screen.getByText("Résultat")).toBeTruthy();
    expect(screen.queryByText("Outcome")).toBeNull();
    expect(screen.queryByRole("button", { name: "Look up" })).toBeNull();
  });
});
