# Test plan: e2e (the browser suite)

full plan: `docs/test-plans/web-app.md` (WEB-xx) and `docs/contracts/api/web.md`, section 11 (Wxx, WBx).

```
docker build -f tests/e2e/Dockerfile --target test .                    # E1 to E8 (unit, no platform)
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm e2e          # the suite (L4), on the running platform
IFP_LOCAL_ROUTE=stub docker compose --profile test run --rm -e E2E_GATE=true e2e   # the merge gate: also WEB-14's build
```

The suite runs Chromium in the job `e2e`, which shares the network namespace of `edge`, so it opens
`http://localhost:8080`, `:8081` and `:8082` exactly as a person does (README.md, "How it reaches the
platform"). People, passwords, cells and contexts are read from the files the welcome banner is made
from (`app/demo_world.py`), never typed into a test.

## Branch 38 (the portal's new look)

No selector of this suite had to change: the screens in Mantine keep every role, name, label and
class the suite reads (`portal/web/README.md`, "The look"), the Agent and Time chips are still native
selects, the tab names are still the tabs' names, and the graph's legend and details panel sit outside
`figure.graph` (its nodes, links and the pan from its top left corner are as before). Keycloak's form
in the theme "ifp" keeps `#username`, `#password` and `#kc-login`. The suite was not run in branch 38
(the running platform belonged to branch 37); the gate runs it, with `portal/web/checks/design_browser.sh`
for the screenshots.

## Unit cases (built into the image's test stage)

`tests/test_runner.py`, run by `docker build -f tests/e2e/Dockerfile --target test .`.

| # | Case | Test |
|---|---|---|
| E1 | the defaults are the addresses a person uses (8080, 8081, 8082), gate off, build user rob.risk, 300 s per answer | `test_e1_the_defaults_are_the_addresses_a_person_uses` |
| E2 | each required setting, when missing, is named; a wrong `IFP_SERVICE`, origin, timeout or `E2E_GATE` is refused by name; a missing setting stops the job with a plain message and no traceback | `test_e2_*` (9 tests) |
| E3 | the demo world is the banner's: 16 people in its order, `rob.risk`'s password, role, cell, three contexts in order, agents (risk, research), display name; `nina.none` has no role, context or agent; stewards and officers; every password is `demo-<user>` | `test_e3_the_demo_world_is_the_one_the_banner_prints` |
| E4 | every person asks in every cell where they work (20 person-cell pairs; the context is the first one where the first agent of their job role has a standing build); nobody asks where they have no context; the realm file and demo-users.yaml must name the same people | `test_e4_*` (2 tests) |
| E5 | extra arguments of the job go to pytest | `test_e5_extra_arguments_go_to_pytest` |
| E6 | the suite collects; its cases name every WEB case from WEB-07 to WEB-25; WEB-12 has 20 asking cases and the cases of `nina.none` in both cells | `test_e6_the_suite_collects_and_covers_web_07_to_web_25` |
| E7 | the gate case (WEB-14's build) is skipped, with its reason, unless `E2E_GATE=true` | `test_e7_the_gate_case_is_skipped_unless_the_gate_runs_it` |
| E8 | Chromium starts in this image as user 10001; the WEB-10 watcher is installed before the page's scripts; the recorder sees requests and bodies | `test_e8_chromium_starts_in_this_image_and_the_recorder_sees_requests` |

## Browser cases (L4, the running platform)

| Id | What the suite does | Test (`suite/`) | Result on ifp-main (stub) |
|---|---|---|---|
| WEB-07 | `rob.risk` opens 8080, lands on the sign-in screen (EU cell), signs in on 8082 with the printed login; the picker lists exactly his three contexts in the banner's order; the badge says EU; his name in the frame | `test_web_07_10_slice.py::test_web_07_*` | pass |
| WEB-08 | "Mandate M-EU-001 (EU)", Ask before typing: the context band (context and cell), agent chip "Automatic", time chip "Latest", the model route line "... inside the EU cell", an empty box | `::test_web_08_*` | pass |
| WEB-09, WEB-10 | the slice question: status lines, then "Evidence verified", markers, every Facts row verified, the Receipt with an audit reference and "Local model ..., ran in the EU cell"; the event stream came through the door as `text/event-stream`, not compressed; nothing refused under the CSP. WEB-10: a watcher installed before the page's first script saw no answer text while progress was shown and none before the receipt | `::test_web_09_10_*` | pass |
| WEB-11 | `rob.risk` picks the Risk agent on the chip in M-EU-001 and the Research agent in Public (EU): each turn is answered by that agent (the title names it). An agent the chip does not offer there (Research in M-EU-001), sent anyway: one plain refusal sentence, no answer | `test_web_11_change_agent.py` (2 tests) | pass |
| WEB-12 | every person, in every cell where they work (20 pairs: 11 EU, 9 US): signs in on that cell's portal, sees exactly their contexts of that cell, picks the first context where their role's first agent has a view, clicks one of that agent's suggested questions (it fills the box and does not send), sends it: "Evidence verified", markers, verified Facts rows, the title names the agent, the Receipt names the model of that cell. Every person without a context in a cell (`nina.none` in both; the people of one cell in the other: 12 pairs) reads "You have no working context in the <CELL> cell." and cannot reach Ask | `test_web_12_every_person.py` (32 tests) | pass (32) |
| WEB-13 | `gina.global` asks on 8080, then opens 8081 in the same browser: signed in without a password, US badge, US contexts only, a US session (`me.cell` us), none of the EU history; both cells' session and CSRF cookies; the EU session still works, then ends on sign-out; no body the US portal sent holds the EU conversation | `test_web_13_two_cells.py` | pass |
| WEB-14 | `rob.risk`, "Choose dates" with an earlier pair (the first month end of 2026 without a view, June first): "No view exists for that date." with "Build one (takes minutes)", no answer, the header names the date. At the gate, as `E2E_BUILD_USER`: "Build one", progress lines "Building a view for that date: ...", then the answer with "True as of <date>, as known on <date>", and no source left out on the Withheld tab (the risk agent reads only products that record when their rows became known; the left-out sentence itself is `portal/web` answer.test.tsx) | `test_web_14_earlier_date.py` (2 tests) | first half pass; the build: gate only (uses one of 3 builds a day), not run here |
| WEB-15 | not entitled: the turn request's context id rewritten to `eu-rl01`: "You are not entitled to work in this context." with "Choose another context", the question kept, no answer. View too stale, feed not running, not recorded: caused by `checks/web15_refusals.sh` on a platform nobody else uses (the refresh stopped and the view's publication moved back 8 days; `live-db-eu` stopped; `ask-service-eu` taken off `eu-control` while the model writes), each case run with `WEB15_CAUSED=<case>`, the platform put back; skipped in a plain run. No model permitted (branch 39): caused by `checks/web15_refusals.sh` too, `local-llm-eu` stopped on a platform with the real local model; the gateway's health check reports the local route unavailable (`local_route_unavailable` in its log), the turn is refused, the model is started again and the gateway reports the route available by itself (L1: `portal/web` `history.test.tsx`; the gateway's case 29) | `test_web_15_refusals.py` (5 tests); `checks/web15_refusals.sh` | not entitled pass; view too stale, feed not running, not recorded **pass** (branch 37, real local model, 158 s); no model permitted: written in branch 39, not run yet (needs the full stack with the real local model: the gate) |
| WEB-16 | `rob.risk` asks in M-EU-002; History lists the conversation (1 question); opening it reopens the answer. `carl.compliance` asks on Restrictions to restrict the subject of a cited fact, `cora.compliance` approves on Approval requests ("Done"); the conversation then shows "This answer relied on information that has since been restricted. Ask again." with no answer text and nothing to rate; the restriction is lifted by the same two people (Lift, Ask to lift, Approve) and the answer reopens again | `test_web_16_history.py` | pass |
| WEB-17 | after a whole session (ask, follow-up, feedback, pin, Library, History, Help, sign-out): the only cookies of ours are `ifp_eu_session` (HttpOnly) and `ifp_eu_csrf`; localStorage, sessionStorage and IndexedDB empty; no signed token in any JSON or HTML body the browser received; no address holds the question text (WB3 to WB5) | `test_web_17_19_22_session.py::test_web_17_*` | pass |
| WEB-18 | every request of that session went to 8080, or to 8082 during sign-in (WB6); every changing request to `/api/` carried the CSRF header named by `GET /api/v1/me` with the cookie's value (W12) | `::test_web_18_*` | pass |
| WEB-19 | "Not helpful" offers Wrong, Out of date, A source is missing, I should not be able to see this, and no text box; "Out of date" is sent (`category` stale) and thanked; W5: the follow-up is answered in the same conversation | `::test_web_19_*` | pass |
| WEB-20 | `stella.steward`: Steward area, no Oversight; a mandate query behind no wall shows no walled value; "All walls" without an approval asks for a second person and Run stays disabled; the same query sent anyway: 403 `all_walls_not_approved`. She requests all-walls access (pending); `carl.compliance` approves ("Not needed" executed); her request shows "Approved" with a countdown; the console shows the approved request with a countdown, sends its id and shows the rows behind walls (WALLMARK-MEU001). She cancels the window at the end | `test_web_20_21_steward_oversight.py::test_web_20_*` | pass |
| WEB-21 | `carl.compliance` alone asks to add a restriction (an issuer id that does not exist): the screens say a second person must decide; his request is marked "(mine)" with Cancel and no Approve; his own approval sent anyway: 403 `same_person`; nothing is restricted; he cancels it | `::test_web_21_*` | pass |
| W28 | `rob.risk` opens `/oversight/approvals` by its address: no menu entry, the refusal panel, no table | `::test_w28_*` | pass |
| WEB-22 | Help: True as of, As known on, Verified, Withheld, Live, Which model answered and where, walls in a view of an earlier date are today's | `test_web_17_19_22_session.py::test_web_22_*` | pass |
| WEB-23 | `tom.trader` asks the Trading agent's suggested "What is the latest price of Northwind Energy SE?" in M-EU-001: a Facts row carries the "live" label and its time (Known at, UTC); the Time tab says "Includes live values" | `test_web_23_24_live_and_graph.py::test_web_23_*` | pass |
| WEB-24 | the Graph tab of a `rob.risk` answer: the drawn nodes (`data-node-id`) and links (`data-from`, `data-to`, `data-label`) equal those the rule of web.md 5.4 gives from the cited facts of the turn as the page reads it; opening the tab fetches nothing; the picture is React Flow: "Zoom in" changes the view, dragging the background pans it, dragging a node moves it | `::test_web_24_*` | pass (after the Graph tab was built, see below) |
| WEB-25 | keyboard only: Tab to "Sign in", Enter; the sign-in form by Tab and typing, Enter; Tab to the context card, Enter; Tab to the question box, type, Enter sends; Tab to the Evidence tabs, arrow keys to Receipt; every portal control that took the focus on the way had a visible focus (outline) and a name | `test_web_25_keyboard.py` | pass |
| WEB-30 | branch 56a (web.md 4.4): on the sign-in screen choose FR; the screen is in French, `<html lang>` is `fr`, the choice is in localStorage `ifp-lang`; « Se connecter » carries `lang=fr`; Keycloak's page has `ui_locales=fr`, `<html lang="fr">` and the button « Se connecter »; after signing in the frame is in French; localStorage holds only `ifp-lang` | `test_web_30_french.py` | portal part pass (27 Dec, the running stack); the Keycloak page stayed English there because that install's realm predates the locales (imported only into an empty identity database, runbook section 5); pending a run after the identity volume reset or a clean install |
| WEB-32 | branch 56b (query-plans.md; drawing 08): rob.risk, "Public (EU)", Research agent: "List all the issuers"; the answer cites facts; the Facts tab says "Built for this question, not a reviewed query.", shows the plan, the facts name issuers and carry the mark `plan` | `test_web_32_query_plan.py` | pass (27 Dec, the running stack on the local model, 81 s; after three fixes, see the plan entry of 56b) |
| W13 | cross-region: `gina.global` looks for "Add totals from the other cell" | `test_w13_cross_region.py` | expected failure (xfail, strict): left out of this build (branch 34) |

## What the suite found

| Failure | Cause | Fix | Where |
|---|---|---|---|
| WEB-24 failed: no picture on the Graph tab | the web application's Graph tab was still the sentence "not part of this build yet" | the Graph tab, by the rule of web.md 5.4, drawn with React Flow and laid out by elkjs (`portal/web/src/answer/graph.ts`, `GraphTab.tsx`, `GraphCanvas.tsx`, L1 `graph.test.tsx`; `portal/web/TESTPLAN.md`, branch 36) | service code (portal/web, served by edge) |
| WEB-20 failed once: no "Steward" link | the test looked for the menu while the page was still on `/` after the sign-in | wait for the menu's link before counting | the test |
| the Graph tab's L1 test failed once in the edge build | the layout library is loaded and run on first use and took 2.2 s under load, more than Testing Library's default 1 s | the test waits up to 15 s for the picture | the test |

## Measured

On `ifp-main` (both cells, stub route, shared with the barrier-test writer), Chromium headless shell
1.66.1:

| Run | Cases | Time (pytest; whole command) | Memory peak of the job |
|---|---|---|---|
| `docker run` in the network namespace of a second edge with the new web build (no host ports) | 51 passed, 5 skipped, 1 xfailed | 204 s | 368 MiB (limit 2048 MiB) |
| `IFP_LOCAL_ROUTE=stub docker compose -p ifp-main --profile test run --rm e2e`, first run (Compose built `ifp/python-base`, `ifp/edge` and `ifp/e2e` and recreated `edge` with the new web build) | 51 passed, 5 skipped, 1 xfailed | 128 s | 359 MiB |
| branch 37, the clean run with the **real local model** (default route, no key): `docker compose -p ifp-main --profile test run --rm e2e` - WEB-12's 20 people each asked a suggested question of their agent and got a cited, verified answer with a receipt naming the local model (definition of done, item 4) | 51 passed, 5 skipped, 1 xfailed | 747 s; 767 s | see `docs/runbook.md` |
| the same, second run (nothing built or recreated) | 51 passed, 5 skipped, 1 xfailed | 149 s; 174 s | 287 MiB |
| the same, third run, on the committed suite (only `ifp/e2e` rebuilt; nothing recreated; the machine busy with the other suite) | 51 passed, 5 skipped, 1 xfailed | 260 s; 304 s | 255 MiB |
| after the Graph tab moved to React Flow: `edge` rebuilt (`compose build image-edge`, then `up -d --build --no-deps edge`), then the same command (only `ifp/e2e` rebuilt; `edge` not recreated) | 51 passed, 5 skipped, 1 xfailed | 263 s; 329 s | 367 MiB |

Before the Graph tab existed, the first run on the unchanged platform: 49 passed, 2 failed (WEB-24 and
the WEB-20 race above), 132 s. A question on the stub route is answered in about 2 s.

The image `ifp/e2e` is 1.43 GB (Chromium headless shell and its system libraries, fonts, pytest).
