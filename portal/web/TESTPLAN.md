# Test plan: portal/web

The cases of `docs/test-plans/web-app.md` (WEB-xx) and of `docs/contracts/api/web.md`, section 11
(Wxx, WBx), as far as branch 23 delivers them. Unit and component tests use Vitest with Testing
Library and jsdom, against a mocked `fetch` and a fake `EventSource` (`src/test/fakes.tsx`); the
example bodies are those of `portal.md` (`src/test/fixtures.ts`).

```
docker build -f portal/web/Dockerfile --target test .     # WEB-01, WEB-02 and every unit test
docker build -f portal/web/Dockerfile --target build .    # production build + WB9
COMPOSE="docker compose -p ifp-main" sh portal/web/checks/slice_browser.sh   # the slice in Chromium (author's L4 smoke)
```

The type check and the unit tests also run when the front door is built
(`docker build -f deploy/images/edge/Dockerfile --target test .`, stage `web-test`).

## Acceptance of branch 23 (WEB-01 to WEB-06)

| Id | What | Where | Result |
|---|---|---|---|
| WEB-01 | Type check (`tsc --noEmit`, TypeScript 7.1.2), lint (`oxlint --deny-warnings`, 188 rules), unit tests (`vitest run`) in the Node build stage; the build fails otherwise | `Dockerfile`, stage `test` | pass |
| WEB-02 | The client written again from `portal/api-contract/portal.openapi.json` equals the committed `src/api/generated` byte for byte | `scripts/api-check.mjs` (`npm run api:check`), stage `test` | pass (66 files). Also shown to fail: one edited generated file, and a changed document (`maxItems` 2 -> 3), each exit 1 with the file named |
| WEB-03 | Event-stream reader: events in order; a dropped connection resumes with the last event id and draws nothing twice; an `error` event becomes a visible event and `done` closes the source; `stream_interrupted` is not shown; lost after five reconnects; one stream per tab | `src/api/turnStream.test.ts` (10 tests) | pass |
| WEB-04 | A sentence with no citation, and one whose only citation is not verified, is shaded "not backed by a cited fact" | `src/answer/answer.test.tsx`, "AnswerText" | pass |
| WEB-05 | Time tab with as-of 18 Dec 2026 and known-at 21 Dec 2026: "True as of 18 Dec 2026, as known on 21 Dec 2026" | `src/answer/answer.test.tsx`, "TimeTab" | pass |
| WEB-06 | Withheld with count 12 and the standing flag: "12 items are outside your view..." and the standing notice, nothing else, even when the event carries per-answer, per-type or per-entity fields | `src/answer/answer.test.tsx`, "WithheldTab" | pass |

## What it must do (web.md 11)

| # | Case | Test |
|---|---|---|
| W3 | Facts, Time, Withheld, Receipt drawn from the example of portal.md 7.4 (Graph: later build) | `answer.test.tsx`: FactsTab, TimeTab, WithheldTab, ReceiptTab, AnswerView |
| W4 | sentence without a marker; sentence whose only citation is not verified | `answer.test.tsx`: AnswerText |
| W8 | stream drops after event 5 and comes back: no event drawn twice, the turn completes | `turnStream.test.ts`; `conversation.test.tsx` "draws no event twice" |
| W9 | `done` without `text`: `GET /api/v1/turns/{id}` is read and the turn drawn | `conversation.test.tsx` |
| W12 | every changing request carries the CSRF header with the cookie's value | `http.test.ts`; Cancel and Sign out in the screen tests |
| WB1 | the model route line is on the page before Send is enabled; `shown_model_routes` equals the routes named | `text.test.ts` (every case of section 7); `screens.test.tsx` (the request body) |
| WB2 | no model permitted: Send disabled, no `POST /api/v1/turns` | `screens.test.tsx`; `text.test.ts` |
| WB3 | nothing in browser storage | lint rule `no-restricted-globals` (localStorage, sessionStorage, indexedDB, caches); `localStorage`/`sessionStorage` empty after the Ask and Answer tests; in Chromium: `checks/slice_browser.mjs` |
| WB5 | no question text in an address | `screens.test.tsx` (every request address); Chromium |
| WB7 | Withheld renders the sentences of 5.5 and nothing else | `answer.test.tsx` |
| WB9 | the built files contain no 8080, 8081, localhost address or service name; only `index.html`, `favicon.svg`, `assets/<name>.<hash>.js|css` | `scripts/check-dist.mjs`, stage `build` |
| 5.1 | sign-in: cell badge, sentence, plain link with a safe `next`; signed-in person sent on | `screens.test.tsx` "sign-in" |
| 4.3 | frame: cell badge and switch (EU and US), person, menu by `me.areas`, context band (last used after a reload) | `screens.test.tsx` "the frame" |
| 5.2 | context picker: cards, last used, `PUT /api/v1/contexts/last`, opens Ask | `screens.test.tsx` |
| 5.3 | Ask: Automatic / Latest by default, suggestion fills without sending, Enter sends and Shift+Enter does not, agent and time pair as chosen, a date in the future keeps Send disabled, counter from 1800 and at most 2000, refusal keeps the text | `screens.test.tsx` "Ask" |
| 5.4 | progress lines replaced by each new one; no answer text before `done` (fix A3); "Evidence verified" from the receipt; Cancel; "The connection was lost" and "Reload answer"; "change" shows each alternative's model route, cancels, sends the same question to the named agent | `conversation.test.tsx` |
| - | the typed client builds only paths under `/api/v1`; `next` and the events address are never another site | `generated.test.ts` |
| - | sign-out: `POST /api/v1/auth/logout` with CSRF, data dropped, sign-in screen | `screens.test.tsx` |
| 10 | `me` fails: "The portal cannot be reached" with "Try again"; unknown route: "There is no such page" | `screens.test.tsx` |

## Each refusal (web.md 11)

| # | Case | Test |
|---|---|---|
| W20 | the sentence, reference and action are the same as HTTP error and as `error` event | `screens.test.tsx` (HTTP 403 with reference); `conversation.test.tsx` (event with reference and "Try again"); one component, `RefusalPanel` |
| W21 | a code missing from the table: its `message` and "(code: ...)" | `text.test.ts` |
| - | every code of portal.md 6, 7.4, 7.7 and 8.4 has an entry in `src/text/refusals.ts` | `text.test.ts` |
| - | branch 39: `no_approved_query` shows the platform's whole sentence (what the agent can answer), its own first part when the message is missing or other; action "New question" | `text.test.ts` "shows the platform's whole sentence for no_approved_query" (L1, branch 39: 254 passed) |
| W22 | `no_build_for_time_pair`: "Build one" only with `can_build` | `conversation.test.tsx` (false); `buildOne.test.tsx` (true, and the build flow itself, WEB-14) |
| W23 | 401 on any call: data dropped, `/signin?next=<route>` | `http.test.ts`; `screens.test.tsx` |
| W25 | 403 `csrf_failed`: one `GET /api/v1/me`, one retry, then the error | `http.test.ts` |
| W26 | `/signin?error=` each of the four codes | `screens.test.tsx` |
| W27 | stored turn `restricted_since`, `erased`, `none`; 403 `not_entitled`; also `shown` without a receipt (not shown, never as verified) and `pending` (the stream opens) | `conversation.test.tsx` |
| W29 | empty context list: the sentence of 5.2; Ask cannot be reached | `screens.test.tsx` |

## Branch 27: "Build one" (WEB-14)

| Id | Level | What | Where | Result |
|---|---|---|---|---|
| WEB-14 | L1 (component) | Ask with the Risk agent and an earlier date (as-of and as-known-on 30 Jun 2026): the stream's `no_build_for_time_pair` with `can_build` shows "No view exists for that date." and "Build one (takes minutes)"; the click sends the same question as a new turn (`conversation_id: null`) with `build_if_missing: true` and the same time pair, agent and shown model routes; the new turn's progress lines "Building a view for that date: queued / building / testing / ready. This takes minutes.", each replacing the one before, no answer text before `done`; then "Evidence verified", the Time tab "True as of 30 Jun 2026, as known on 30 Jun 2026", the Withheld tab names `internal.engagements` as left out | `src/screens/buildOne.test.tsx` | pass |
| WEB-14 | L4 | the same on the platform, in a browser | the server side: `services/ask-service/checks/build_on_request_check.sh`; the browser case: branch 36 (`tests/e2e`) | server side pass (integration of phase D, 52 s); the browser case: branch 36 |

No screen code changed in branch 27: the "Build one" action, the progress lines and the
left-out sentence were built in branch 23; branch 27 adds the test of the whole flow. Measured
with the image's `test` stage: type check clean, oxlint 0 warnings and 0 errors, 97 unit tests
in 8 files pass, WEB-02: the committed client (66 files) equals the generated one.

## Branch 31: the steward and oversight areas

| Case | What | Where | State |
|---|---|---|---|
| W11 | each steward table loads through its relayed path, same-origin, no Authorization header | `stewardship.test.tsx` "the steward area" | passes; the e2e half (real sign-ins) is branch 36 |
| W15, WEB-20 | without an approved window the "All walls" switch asks for a second person and sends nothing; with one, a countdown shows the time left, the approval id is sent and walled rows appear; entity addresses shown as opaque ids; "My requests" asks with a reason from the list and cancels | `stewardship.test.tsx` "all walls for a data steward" | passes (L1); WEB-20 as L4 with the real platform: `services/oversight-service/checks/stack_check.sh` (API path) and branch 36 (browser), not run yet - integration |
| W16, WEB-21 | the forms post the bodies of 5.9 (add, lift with `reason_code` in the query, erasure), no free-text field; the screen says a second person must decide, offers no Approve on one's own request, and shows the platform's `same_person` refusal when bypassed; the execution in words | `stewardship.test.tsx` "the oversight area" | passes (L1); L4 half as WEB-20 |
| W24 | 403 `fresh_sign_in_required`: "Sign in again" loads `/api/v1/auth/login?fresh=1&next=<route>` | `stewardship.test.tsx` | passes |
| W28 | an area opened by its address without the role: the refusal panel, no table, no menu entry | `stewardship.test.tsx` | passes |
## Branch 32 (feat/portal-history-and-reopen)

WEB-15, WEB-16, WEB-19 and WEB-22 are L4 cases (a browser on the running platform; branch 36's e2e
job owns the suite). Their L1 parts are unit tests in `src/screens/history.test.tsx`. On the
running platform: `checks/history_browser.sh` (Chromium: W5, W7, WEB-15's forced context id,
WEB-16 first half, WEB-19, WEB-22) and `portal/api/checks/history_check.sh` (the API half, with
the restriction step of WEB-16, possible since branch 31). Both pass on the full stack (integration of
phase D, `ifp-main`, stub): `history_browser.sh` 23 ok in 10 to 11 s, three runs in a row. Its first
run failed: the walk waited for "Evidence verified" while the first answer was still on the page and
clicked that turn's feedback 200 ms before the follow-up folded it away; it now waits until the first
answer's view is gone.

```
COMPOSE="docker compose -p ifp-main" sh portal/web/checks/history_browser.sh
```

| Id / # | What | Test | Result |
|---|---|---|---|
| WEB-15 (L1 part) | not entitled (forced context id, as HTTP error on Ask), view too stale, no model permitted, feed not running (`live_db_unavailable`), not recorded: one plain sentence each, with the reference, never an empty answer | `history.test.tsx` "the refusals of WEB-15" (6 tests) | pass; L4 not run yet - integration |
| WEB-16 (L1 part) | History: open a conversation, the answer reopens (fresh read); after a restriction `restricted_since` shows the question and "This answer relied on information that has since been restricted. Ask again." only, nothing to rate | `history.test.tsx` "History" | pass; L4 (with a real restriction, branch 31 merged) not run yet - integration |
| WEB-19 (L1 part), W6 | "Helpful" sends `{rating: 1, category: "helpful"}` with CSRF; "Not helpful" offers the four reasons and no text field exists; "Out of date" sends `stale`; "I should not be able to see this" answers "Thank you. Compliance has been told."; a given feedback shows as given; `turn_not_answered` its sentence | `history.test.tsx` "feedback under an answer" | pass; L4 not run yet - integration |
| WEB-22 (L1 part) | Help explains as-of and known-at, verified, withheld, live, which model answered, and that walls in a view of an earlier date are today's; it makes no call of its own | `history.test.tsx` "Help" | pass; L4 not run yet - integration |
| W5 | follow-up: the request carries the conversation id, the conversation's agent and its time pair (latest and fixed), the model route line above the box; no agent or time chip; disabled while a turn runs and opened at `done`; no model permitted: Send disabled, nothing sent; `conversation_pinned` keeps the text and shows the sentence | `history.test.tsx` "the follow-up box" | pass |
| W7 | pin / unpin under an answer (PUT, DELETE); History grouped by context, filter, "Show archived", Archive / Restore (PATCH with CSRF), titles only, no turn read for the list, titles still listed when the platform is down; Library lists pins, Unpin (DELETE with CSRF), a pin opens its conversation at that turn (`?turn=`), no saved questions, no shared links | `history.test.tsx` "History", "Library", "pin under an answer" | pass |

## Branch 36 (feat/proof-browser-tests): the Graph tab (WEB-24)

The Graph tab was still a sentence ("not part of this build yet"); the browser suite's WEB-24 found
it. `src/answer/graph.ts` holds the rule of web.md 5.4: one node per distinct `subject.id` of a
cited fact (label `subject.label`, colour by `subject.class`), and for each value of a cited fact
that is a string equal to another node's id or shaped like an id (`^[A-Z]{2,4}(-[A-Z0-9]+)+$`) a node
for that id and a link from the subject labelled with the column name; a fact of a total draws
nothing; nothing is fetched. `src/answer/GraphCanvas.tsx` draws it with React Flow
(`@xyflow/react` 13.1.0), the node positions laid out by elkjs 0.12.2 (layered, left to right): a
person can pan (drag the background), zoom (wheel, pinch, the + and - buttons, fit) and drag a node,
and a link follows its nodes. Each node carries `data-node-id`, each link `data-from`, `data-to`,
`data-label`; React Flow's attribution link stays in the corner. `src/answer/GraphTab.tsx` loads the
picture with `React.lazy` when the tab is first opened: React Flow, its stylesheet and elkjs are one
chunk (`assets/GraphCanvas.<hash>.js`, 1.71 MB, 538 kB gzip, and `assets/GraphCanvas.<hash>.css`,
16 kB); a plain list under the picture says the same for a screen reader. (A first version drew a
plain SVG without React Flow; the owner chose React Flow, as web.md's stack row says.)

`scripts/check-dist.mjs` (WB9) now also accepts three strings that are never requested: the namespace
of ELK's option names (`http://www.eclipse.org`), the link in the bundler's error message for a chunk
that cannot be loaded (`https://rolldown.rs`) and React Flow's attribution and error-message links
(`https://reactflow.dev`, a link a person may follow, never a request of the page); `vite.config.ts`
names a chunk of a file with dots in its name `<name-with-dashes>.<hash>.js`, so dist/ keeps the form
`assets/<name>.<hash>.js`. `src/test/setup.ts` lets `findBy...` and `waitFor` wait 5 s instead of
Testing Library's 1 s: on the loaded build machine the first test of `history.test.tsx` (the whole
application rendered cold) failed twice in four runs at 1.5 s.

| Id | What | Test | Result |
|---|---|---|---|
| WEB-24 (L1 part), W3 | the rule above: nodes and links from cited facts only; facts not cited and facts of a total draw nothing; only id-shaped strings or ids of other nodes make links; long labels are cut (whole label in the node's title); elkjs places subjects left of their values; React Flow draws every node and link with its ids and the zoom buttons; no `fetch` | `src/answer/graph.test.tsx` (6 tests; React Flow in jsdom with stand-ins for `ResizeObserver`, `DOMMatrixReadOnly` and `getBBox`) | pass (151 tests in 11 files with the rest) |
| WEB-24 (L4) | the same in Chromium on the running platform, compared with the turn as the page reads it; "Zoom in" changes the view, dragging the background pans it, dragging a node moves it | `tests/e2e`, `test_web_24_the_graph_is_drawn_only_from_the_cited_facts` | pass (`tests/e2e/TESTPLAN.md`) |
| WB9 | dist/ after the change: 6 files, the same for both cells, nothing from another origin | `scripts/check-dist.mjs` | pass |

The L4 cases of the earlier branches (WEB-07 to WEB-25) are now the e2e job: `tests/e2e/TESTPLAN.md`.

## Branch 38 (feat/portal-design-mantine): the look

Presentation only (Mantine 9, the owner's mock-ups). The tests of the earlier branches pass
unchanged except where a screen's structure changed, each updated in the same commit as its screen
and never loosened: the five tabs are found by their names, one by one (a count now stands beside
three of them), a fact's data product and owner are two pieces of one cell, a graph node's label is
read from its label element (the kind's name stands above it), and the graph's colour is by kind,
no longer a hash of the class. The test time limit is 20 s per test (the first test of a file
renders the whole application cold with Mantine; waits inside a test stay at 5 s).

| Id | What | Where | Result |
|---|---|---|---|
| D1 | Contrast: every text colour on its background, light and dark, at least 4.5:1: text, secondary text, links, errors and placeholders on page, card and raised bands; white on the action blue and on each agent's accent; each agent's ink on its pale background and on a card; Mantine's light variant of each agent colour; the demo banner, the ok, warning and refusal colours; each graph node kind's name and label on its fill; the sign-in page's note on its navy. The colours of the mock-ups (blue `#1971c2`, the five agents, text `#212529`, secondary `#495057`) | `src/theme/theme.test.tsx` | pass (87 pairs in each scheme) |
| D2 | Light and dark: the switch in the frame changes `data-mantine-color-scheme` on the page; the choice is kept in memory only (no storage, no cookie) | `src/theme/theme.test.tsx` | pass |
| D3 | One look per agent on Ask: only the agents of the person's context, Automatic first (rob.risk: Risk and Research; a person with one agent: that one); each with its colour and its icon; choosing one (in the list or in the Agent chip) gives its card ("Ask the Research agent", its description, what it reads), its colour on Send, its suggested questions and its recent conversations; an unknown agent id looks like Automatic; the screen makes only its calls (me, contexts, suggestions, the conversations of the context) | `src/screens/askLook.test.tsx` | pass (5 tests) |
| D4 | "Ask the <agent> about it" on the Graph tab opens Ask in the conversation's context with that agent and a question about the node in the box; nothing is sent; the question is in no address | `src/screens/askLook.test.tsx` | pass |
| D5 | The refusal notice: title by kind, the table's sentence word for word, the reference with its copy button, at most one action; no reference line without a reference; an unknown code: its message and code; every code of the table has a title | `src/components/refusalPanel.test.tsx` | pass (4 tests) |
| D6 | The answer: the tab names, the counts beside Facts, Graph and Withheld and their descriptions ("1 fact", "117 items outside your view"); the dates and the model as labels | `src/answer/answer.test.tsx` | pass |
| D7 | The graph: node kinds from the class, or from an id's prefix for a value-only node (the class wins); each node's kind name, label, colour variable and shape; the legend lists the kinds drawn once each with their shape; zoom in, zoom out and fit; the details panel (kind, label, id, citing facts, links, source), "Show in Facts" opens the first citing fact, "Ask the <agent> about it" names the agent for the kind if the context offers it, else the answering agent | `src/answer/graph.test.tsx` | pass (10 tests) |
| D8 | Accessibility, L1: axe-core 4.14.1 (WCAG 2.0 and 2.1, A and AA, plus `tabindex`) on 26 screens and states, each in light and dark: sign-in (and with an error), context picker, Ask (and with a refusal and fixed dates), the answer on its five tabs (the graph with a node chosen), the feedback reasons, a running turn, History, Library, Help, an unknown address, the menu's drawer, the seven steward screens, the three oversight screens; no positive tabindex; every button has a name. Contrast: D1 (jsdom computes no colour) | `src/a11y/a11y.test.tsx` | pass (55 tests: 26 screens x 2 schemes, a running turn x 2, keyboard order and names). It found two faults, fixed: the drawer's close button had no name; the graph's selection handler was unstable and made React Flow loop once a node was chosen from the list |
| D9 | No address of another site in any of those screens (src, href, styles): only React Flow's attribution, the other cell's portal and a glossary term's FIBO link, which are links and never fetched; no img, script, iframe, link or source from elsewhere | `src/a11y/a11y.test.tsx` | pass (26 tests) |
| D10 | The built files: the fonts are bundled (`assets/inter-*.woff2`); no style sheet has an `@import` or a `url()` of another site; the rest of WB9 as before (Mantine's error-message link `https://mantine.dev` is a name, never requested) | `scripts/check-dist.mjs`, stage `build` | pass (14 files, 8 of them fonts) |
| D11 | The front door serves the bundled font: 200, `font/woff2`, cached for a year; `/srv/web` holds the font and nothing else new | `deploy/images/edge/tests/run-tests.sh` (EDG-17, E4) | pass (162 route tests) |
| D12 | In Chromium on the running platform: the screens in light and dark as screenshots for the owner (sign-in, Keycloak's form, Ask with the Risk agent, the Facts and Graph tabs, History, Library, the narrow menu, a steward and an oversight table), Keycloak's form with the demo hint and the cell badge, Inter loaded, every request listed and none to another site (fonts included) | `checks/design_browser.sh` | written; not run in this branch (the running platform was branch 37's); the gate runs it |

The browser suites (`tests/e2e`, `checks/slice_browser.sh`, `checks/history_browser.sh`,
`deploy/images/edge/checks/s1_browser.sh`): no selector had to change. Every role, name, label and
class they use is still drawn (see README, "The look"); the legend and the details panel of the graph
sit outside `figure.graph`, so its node and link selectors and the pan from its top left corner
still hold; the Agent and Time chips are still native selects. To be run by the gate after P1.

## Branch 48: the marks of graph answers

Plan entry 48: "the portal shows the marks derived, model-derived and 'stopped at the budget' on the
Facts and Graph tabs". The fields are those of `tokens.md` 4.3 and 4.4 (branch 41): a fact's `marks`
(`[]`, `["derived"]`, `["derived", "model-derived"]`; any other text dropped, a missing field `[]`) and
an envelope's `completion` (`{state, reason, steps_reached}`; shown when `state` is `stopped`, at the
budget or at the node cap).

| Id | What | Where | Result |
|---|---|---|---|
| WEB-30 (L1, proposed id) | the reader keeps only the known marks and reads a stopped `completion`; the Facts tab shows `derived`, `model-derived` and "stopped at the budget, N steps reached" (or "at the node cap") as badges on the facts they belong to; the Graph tab says each mark once above the picture, and nothing for plain facts | `src/answer/marks.test.tsx` (4 tests) | pass (L1, `--target test`: 16 files, 258 tests) |
| WEB-30 (L4) | the same on a Research answer of the running platform (research-q16, q22) | the e2e job, after integration | expected to fail until integration/phase-h (query-api of branch 45 writes the fields) |

## Not in this branch

| Case | Delivered by |
|---|---|
| WEB-07 to WEB-25 as browser tests | the e2e job `tests/e2e` (branch 36): `tests/e2e/TESTPLAN.md` |
| W13, W14 (cross-region switch) | branch 34; this build always sends `cross_region: null` |

## Measured

See `README.md`, "Measured".

## Branch 46: the console with Cypher (W18, web.md 5.8)

`src/screens/stewardship/stewardship.test.tsx`, "the console when the list offers cypher": the text
box carries the Cypher summary and a Cypher sample; the query is sent with operation `cypher`; the
answer shows "Copy of the records loaded at <copy_loaded_at>, UTC" and, behind no wall, "Rows about
restricted entities are not shown."; with all walls the note is not shown. The browser form of W18
runs on a test project with the profile `steward-neo4j` (integration).
