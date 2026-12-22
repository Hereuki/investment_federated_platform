# Test plan: portal/web

Unit tests with `vitest`, in `src/cell.test.ts` and `src/App.test.tsx`. They run in a build
stage, together with the TypeScript type check:

```
docker build -f portal/web/Dockerfile --target test .
```

The same tests run again when the front door is built
(`docker build -f deploy/images/edge/Dockerfile --target test .`).

## What it must do

| # | Case | Test |
|---|---|---|
| 1 | Port 8080 is the EU portal. | `cellFromPort` - knows the EU portal port |
| 2 | Port 8081 is the US portal. | `cellFromPort` - knows the US portal port |
| 3 | The page names the EU cell and says the stack is a skeleton. | the placeholder page - names the EU cell and says the stack is a skeleton |
| 4 | The page names the US cell. | the placeholder page - names the US cell |
| 5 | The code passes the TypeScript type check. | `npm run typecheck` in the same stage |

## What it must refuse

| # | Case | Test |
|---|---|---|
| 10 | Any other port gives no cell: 8082, 5173, an empty or missing port, and a name such as `toString` that every object has. | `cellFromPort` - refuses to guess for any other port |
| 11 | On an unknown address the page does not claim a cell. | the placeholder page - does not claim a cell on an unknown address |

## Served pages

That the built page is served on ports 8080 and 8081, that unknown paths get the page, and
that its files are cached correctly is tested with the front door:
`deploy/images/edge/TESTPLAN.md`, cases 5 to 7.

## Not tested

- The page in a real browser*.
- Live reload of the development server (`ifp/web-dev`)*.
