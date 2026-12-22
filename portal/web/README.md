# portal/web - the web pages of the portal

React 19, Vite 8, TypeScript. Every package is pinned to an exact version in `package.json`
and `package-lock.json`.

**Demo branch:** the pages of the one end-to-end demonstration. `/signin` (cell badge, the
sign-in button, the sign-in error sentences) and one Ask screen: pick the working context and
the agent, see where the question would go (the model route, "stub model" when the engine is
the stub), type the question, watch the progress lines, read the answer with its facts table,
the "Synthetic data" notice, the evidence banner and the receipt (audit reference, agent, model
route, operations, build time). The frame shows the cell, "Demonstration: all data is
synthetic", the person and "Sign out".

Calls: `GET /api/v1/me`, `GET /api/v1/contexts`, `POST /api/v1/turns`, the event stream
(`src/api/turnStream.ts`, `EventSource`), `GET /api/v1/turns/{id}` when the stream ended
without text or receipt, `POST /api/v1/auth/logout`. Changing requests carry the CSRF header
named by `/me`.

## Not built in the demo branch

History, Library, Help, conversations and follow-ups, the context picker page, suggested
questions, the time chip, cross-region totals, cancel and "change agent", feedback, pins, the
Graph, Time and Withheld tabs, the steward and oversight areas, the router library, TanStack
Query, and the client generated from the OpenAPI document (`src/api/client.ts` is written by
hand). Unit tests cover the stream reader and the answer view only (16 cases with the cell
and sign-in screen tests); WEB-07 to WEB-10 (browser) are not run.

## How the page knows its cell

The port of its own address: 8080 is the EU portal, 8081 is the US portal (`src/cell.ts`).

## Files

| File | What it is |
|---|---|
| `index.html`, `src/main.tsx` | The entry of the page. |
| `src/App.tsx`, `src/styles.css` | The sign-in and Ask screens. |
| `src/Answer.tsx` | The answer: text, facts table, receipt. |
| `src/api/client.ts`, `src/api/turnStream.ts` | Calls to the portal; the event-stream reader. |
| `src/cell.ts` | Port to cell. |
| `src/*.test.ts`, `src/*.test.tsx` | Unit tests (`vitest`). |
| `package.json`, `package-lock.json`, `.npmrc` | The pinned packages. |
| `vite.config.ts`, `tsconfig.json` | Build settings. |
| `Dockerfile` | The image `ifp/web-dev`: the development server (Compose profile `dev` only). Its stage `lock` makes the lock file again. |

## Who builds it

- **The front door.** `deploy/images/edge/Dockerfile` builds these files in a
  `node:26-alpine` stage (`npm ci`, type check, unit tests, `vite build`) and serves the
  result. This is what a normal start uses. Node is not needed on the host.
- **`ifp/web-dev`.** The Vite development server with live reload, on port 5173 inside its
  container, as user `node`. Only for the Compose profile `dev`.

## Build and test

From the repository root. Only Docker is needed.

```
docker build -f portal/web/Dockerfile --target test .
docker build -f portal/web/Dockerfile -t ifp/web-dev .
```

The first command runs the type check and the unit tests. The cases are in `TESTPLAN.md`.

## Changing a package

Edit the exact version in `package.json`. Then make the lock file again. This runs npm inside
a build stage, so no Node is needed on the host:

```
docker build -f portal/web/Dockerfile --target lock --output type=local,dest=portal/web .
```

It writes `portal/web/package-lock.json`. Then run the test command above.

## Measured

- Type check passes. 16 unit tests pass.
- The development server image was started once: it served the page on port 5173 as user
  `node` and used about 180 MiB.
- The stage `lock` made the same `package-lock.json` as the committed one.
- Live reload: not tried*.
- The page in a real browser: not looked at*.
