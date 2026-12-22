# python-base

This folder holds the image `ifp/python-base`. Every in-house Python image starts from it.

## What is inside

- Python 3.13 (`python:3.13-slim`).
- The pinned packages of `libs/ifp_common/requirements.txt`: FastAPI, Uvicorn, httpx,
  psycopg (with the binary driver), pydantic, PyJWT, cryptography, and what they pull in.
- The package `ifp_common` (source: `libs/ifp_common`).
- The user `ifp`, uid and gid 10001. The image runs as that user.
- `/opt/ifp/requirements.txt` and `/opt/ifp/requirements-test.txt`: copies of the two lists.
  The `test` stage of each service image installs the second one.
- The working folder `/app`. A service image puts its code in `/app/app`.

There is no compiler and no build tool in the image. The wheel of `ifp_common` is built in a
stage that is thrown away.

Size: 247 MB (the Python image it starts from is 179 MB). Measured once on one machine.

## Build and test

Run from the repository root. Only Docker is needed.

```
docker build -f deploy/images/python-base/Dockerfile -t ifp/python-base .
docker build -f deploy/images/python-base/Dockerfile --target test .
```

The second command runs the unit tests of `libs/ifp_common` while it builds.

`docker compose build` builds this image first (service `python-base`) and hands it to
every other in-house build under the name `ifp/python-base`.

## How a service image uses it

```
FROM ifp/python-base
FROM ifp/python-base AS service
...
FROM service AS test
...
FROM service
```

- Line 1 is the same in every in-house Dockerfile. It cannot also name a stage, so the next
  line starts from the same image again, with a name.
- The `test` stage runs pytest while it builds. It is not part of the default build: ask for it
  with `--target test`.
- The last stage is the run-time image.

## Rules

- Every package is pinned to an exact version. The image is built with
  `pip install --no-deps` and then `pip check`, so a package that is missing from the list
  fails the build.
- To change a version: edit `libs/ifp_common/requirements.txt`, build this image, run its
  test stage, then run the test stage of the service images.
- A package that only one service needs goes in that service's own `requirements.txt`,
  not here.

## Not yet

- The Python image is named by tag, not by digest.*
- No scan of the image for known flaws.*

\* Not measured or not done in this branch.
