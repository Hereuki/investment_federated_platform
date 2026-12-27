# Test plan - web application (React)

| | |
|---|---|
| Element | The single-page application people use: React + Vite + TypeScript, built in a Node container and served by the front door |
| Folder | `portal/web/`; browser tests in `tests/e2e/` |
| Design | sections 4.1, 4.4, 4.5, 6.2, 6.3 |
| Enforcement | none - hiding a button is presentation, never a barrier |

## What it must do

1. Show the cell (EU or US) and the working context on every screen.
2. Screens: sign-in, context picker, Ask, Answer (with Facts, Graph, Time, Withheld, Receipt), History,
   Library, Refusal, Steward area, Oversight area, Help.
3. On the Ask screen show, **before sending**: the agent that will answer with a one-line reason and a
   "change" control, the time pair, and the **model route**.
4. Show progress events live; show the answer text only when it arrives as filed.
5. Show each cited fact with source, as-of, known-at, quality, freshness and "verified"; shade a sentence with
   no citation; always write the time pair in words; label live values.
6. Show withheld as one count per view and the standing notice; show every refusal as one plain sentence.
7. Use the typed client generated from the portal's committed OpenAPI document; read the event stream by hand.

## What it must refuse / must not do

- Hold or display any token; call any address other than its own origin's `/api/`.
- Store questions, answers or facts in the browser's storage.
- Show an answer that has no receipt as verified.
- Offer free-text feedback, an editable title or a saved question (fix B4).

## Test cases

| Id | Level | What is done | What must happen | Ties to |
|---|---|---|---|---|
| WEB-01 | L1 | Type-check, lint and unit tests in the Node build stage | Pass; the build fails otherwise | conventions |
| WEB-02 | L1 | Regenerate the typed client from the committed OpenAPI document | No difference from the committed client | design 6.3 |
| WEB-03 | L1 | Event-stream reader: events in order; a dropped connection; an `error` event | Resumes with the last event id; an error event becomes a visible message, not a hang | design 6.3 |
| WEB-04 | L1 | Answer component with a sentence that has no citation | The sentence is shaded "not backed by a cited fact" | design 4.4 |
| WEB-05 | L1 | Time component with as-of 18 Dec 2026 and known-at 21 Dec 2026 | The words "True as of 18 Dec 2026, as known on 21 Dec 2026" | design 4.4 |
| WEB-06 | L1 | Withheld component with count 12 and the standing-notice flag | "12 items are outside your view" and the standing notice; no per-type or per-answer figure exists in the component | fix B5 |
| WEB-07 | L4 | Browser: sign in as the EU risk analyst with the printed demo login | The context picker lists exactly that person's contexts; the cell badge says EU | owner's hand-over rule, design 4.1 |
| WEB-08 | L4 | Pick "Mandate M-EU-001 (EU)"; open Ask | Before typing: the context band, the agent chip "Automatic", the time chip "latest", and the model route "local, inside this cell" | fix F2 |
| WEB-09 | L4 | Ask the slice question | Status lines appear; then the answer with citations, the Facts tab with verified rows, the Receipt with an audit reference and the model that answered | definition of done |
| WEB-10 | L4 | Watch the page during WEB-09 | No answer text is on the page before the receipt exists | fix A3 |
| WEB-11 | L4 | Click "change" on the agent chip and pick another agent | The turn is answered by that agent if policy allows; otherwise a plain refusal | owner's answer on routing |
| WEB-12 | L4 | Each demo user asks one of their agent's suggested questions | Each gets an answer with citations (stub model in the suite; local model in the final run) | definition of done |
| WEB-13 | L4 | Sign in to `http://localhost:8081` (US) in the same browser | A separate session; the EU session still works; the US page shows US contexts only | decision Q2, shape 3 |
| WEB-14 | L4 | Pick an earlier date with no view | "No view exists for that date - build one"; after confirming, progress, then an answer with the earlier time pair in words and the sources left out named | decision D8, fix E4 |
| WEB-15 | L4 | Refusals: not entitled (forced context id); view too stale; no model permitted; feed not running; not recorded | One plain sentence each, with the reason; never a blank screen or an empty answer | design 6.2 |
| WEB-16 | L4 | History: reopen an answer; then after a restriction on a cited fact | First: it opens. Second: "this answer relied on information that has since been restricted; ask again" | design 4.5 |
| WEB-17 | L4 | Inspect cookies, local storage, session storage and every response seen by the browser | One HttpOnly session cookie per cell and the CSRF token; no token, no stored question or answer | design 4.6 |
| WEB-18 | L4 | Inspect every request the page makes | Same origin only; changing requests carry the CSRF header | design 6.3 |
| WEB-19 | L4 | Feedback: rate an answer and pick a category | Sent; no text box exists | fix B4 |
| WEB-20 | L4 | Steward area as a steward without approval; with an approved all-walls session | Without: walled entries are opaque ids, the all-walls query asks for a second person. With: entries are shown, a countdown shows the time left | decision Q3, fix B3 |
| WEB-21 | L4 | Oversight area: one compliance officer tries to add a restriction alone | The screen asks for a second person; the platform refuses a single approval even when the screen is bypassed | fix D5 |
| WEB-22 | L4 | Help screen | Explains as-of and known-at, verified, withheld, live, which model answered, and that walls in a view of an earlier date are today's | design 6.2 |
| WEB-23 | L4 | Trading: an answer with a live price | The value carries a "live" label and its time | design 4.4 |
| WEB-24 | L4 | Graph tab | Nodes and links are drawn only from the cited facts of this answer | design 4.4 |
| WEB-25 | L4 | Keyboard only: sign in, pick a context, ask, read the receipt | Possible without a mouse; every control has a visible focus and a name | basic accessibility |
| WEB-26 | L1 | The language at the first visit: a browser in `fr-FR`, in `en-GB`, in `de-DE`; a stored choice | French; English; English; the stored choice wins | web.md 4.4 (branch 56a) |
| WEB-27 | L1 | The EN/FR switch on the frame and the sign-in screen | The words change at once without a reload; the choice is stored; `<html lang>` follows; the sign-in link carries `lang` | web.md 4.4, 5.1 |
| WEB-28 | L1 | Every screen of each area rendered in French (frame, sign-in, context picker, Ask, answer tabs, history, library, help, refusals, steward, oversight) | French words shown, the English ones absent; platform text (answers, names, codes) unchanged; English output identical to before | web.md 4.4 |
| WEB-29 | L1 | A French entry missing from a catalogue | The type check fails | web.md 4.4 |
| WEB-30 | L4 | In a browser: switch to French, sign in | Keycloak's page is in French; back in the portal, still French | web.md 4.4, portal.md 5.2 |
| WEB-31 | L1 | The Facts tab of an answer whose envelope names `operation.plan`, in English and French; an answer of approved queries | "Built for this question, not a reviewed query." (French: "Construit pour cette question, pas une requête revue.") above the table, the plan folded below, the mark `plan` on each fact; nothing of it for approved queries; an unknown mark dropped | web.md 5.4.1 |
| WEB-32 | L4 | In a browser, Research agent: "List all the issuers" | An answer from a query plan with the notice and the plan; the facts name the issuers of the view | query-plans.md, drawing 08 |

## Test data

- The demo logins printed by `welcome` (read by the test runner from the realm file, not typed into tests).
- The demo builds; a restriction added during WEB-16.

## How to run

```
docker build -f portal/web/Dockerfile --target test .
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm e2e
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm -e E2E_GATE=true e2e    # with WEB-14's build
```

The browser runs in the `e2e` container and reaches the application through the front door, with the same
paths a person uses. Inside a container `localhost` is the container itself, yet sign-in redirects name
`http://localhost:8082`; the browser-test branch (36) solved it by giving the job the network namespace of
`edge` (`network_mode: service:edge` in the topology): there `localhost:8080`, `:8081` and `:8082` are the
front door's own ports, so nothing is mapped or forwarded. The cases, their tests and the measured results:
`tests/e2e/TESTPLAN.md`.
