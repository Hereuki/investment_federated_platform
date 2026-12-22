# portal/web - the web pages of the portal

React 19, Vite 8, TypeScript. Every package is pinned to an exact version in `package.json`
and `package-lock.json`.

**Skeleton:** one placeholder page. It names the cell (EU or US) and says that the stack is a
skeleton: you cannot sign in or ask a question yet. The real pages come with the portal
branch.

## How the page knows its cell

There is no API to ask yet. The page reads the port of its own address: 8080 is the EU
portal, 8081 is the US portal. On any other port it does not guess; it says that the address
is not one of the two portal addresses. (`src/cell.ts`)

## Files

| File | What it is |
|---|---|
| `index.html`, `src/main.tsx` | The entry of the page. |
| `src/App.tsx`, `src/styles.css` | The placeholder page. |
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

- Type check passes. 6 unit tests pass. The built script file is about 220 kB.
- The development server image was started once: it served the page on port 5173 as user
  `node` and used about 180 MiB.
- The stage `lock` made the same `package-lock.json` as the committed one.
- Live reload: not tried*.
- The page in a real browser: not looked at*.
