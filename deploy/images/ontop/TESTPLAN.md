# Test plan: ifp/ontop

The tests are in `services/ontop-supervisor/tests/test_supervisor.py` (standard library
`unittest`; the image has no pytest). They run inside the image while the stage `test` is
built:

```
docker build -f deploy/images/ontop/Dockerfile --target test .
```

The number of a case is the number in its test name (`test_10_...`). The case text is the
test name in plain words.

| # | Case |
|---|---|
| 01 | Healthz answers 200 with exactly three fields. |
| 02 | An empty slot is ready. |
| 02b | A slot with a broken assignment file is not ready. |
| 02c | The skeleton cannot serve an assigned build. |
| 03 | Healthy in steward modes too, with no check claimed. |
| 04 | Health check script passes and fails. |
| 05 | Request id is echoed or made. |
| 10 | A query on an empty slot is 503 slot idle. |
| 10b | A query on a steward endpoint is 503 slot not ready. |
| 10c | Every other path is 501 not implemented. |
| 11 | A query body is never echoed or logged. |
| 12 | A large body still gets the refusal. |
| 13 | Head has no body. |
| 14 | An unknown method is 405. |
| 15 | Garbage instead of http is 400 with the standard body. |
| 16 | No java process is started. |
| 20 | No file means idle. |
| 21 | An idle file means idle. |
| 22 | An assignment is recognised and its password is not returned. |
| 23 | Broken files are invalid never an error. |
| 24 | Steward modes have no slot folder. |
| 30 | Slot settings. |
| 30b | The slot folder has the default of the contract. |
| 31 | Steward settings need no slot. |
| 32 | Refuses missing or wrong settings. |
| 33 | Start with a wrong setting exits 64 and says why. |
| 40 | The process starts serves and stops on sigterm. |
| 50 | The postgresql driver is where ontop looks. |
| 51 | Ontop itself still runs as this user. |
| 52 | Runs as user 10001. |
| 53 | The generated folder is baked in. |
| 54 | Python is the pinned one. |

## Checked by hand (a running container)

In the full start all 20 slots and the 4 steward endpoints are healthy
(`docker compose ps`). Cases 60 and 61 were run by hand with an earlier build of the
supervisor*.

| # | Case | How |
|---|---|---|
| 60 | A slot container with read-only root, `/tmp` tmpfs, no capabilities, and its slot folder mounted read-only from a sub-path of a volume becomes healthy with the contract's health check. | `docker run -d --read-only --tmpfs /tmp --cap-drop ALL -e IFP_SERVICE=ontop-slot-03 -e IFP_CELL=eu -e ONTOP_MODE=slot -e SLOT_NO=03 -e SLOT_DIR=/run/ifp/slot --mount type=volume,src=<volume>,dst=/run/ifp/slot,volume-subpath=slot-03,readonly --health-cmd "python /opt/ifp/supervisor/healthcheck.py" ifp/ontop` |
| 61 | In that container `POST /v1/sparql` gives 503 `slot_idle`, the only process is the supervisor, and `docker stop` ends it within a second with exit code 0. | `docker exec`, `docker top`, `docker stop` |

## Not tested

- Starting Ontop on a real mapping and database: that is not built yet.
- The arm64 image*.

\* Not repeated with this build.
