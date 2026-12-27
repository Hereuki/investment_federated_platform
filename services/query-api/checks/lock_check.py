"""QRY-38 at L2 (branch 45): the algorithm lock (app/algolock.py) on a real PostgreSQL, as two
query API instances of one cell take it with the readers of two builds (unprivileged roles, a
read-only transaction): the second waits 3 s, then 429 algorithm_busy; a confirmed release frees
it at once; a holder whose connection is gone frees it; another cell's key is another lock.
The same steps hold DBS-21 (two builds' readers on the one key: the second refused while the
first holds it, given it once released) and DBS-22 (the lock is transaction-scoped: free when the
transaction ends and when the holder's connection is killed) of docs/test-plans/db-serving.md.

    docker compose -p ifp-t45 -f services/query-api/checks/compose.lock.yaml up --build \
        --abort-on-container-exit --exit-code-from check
    docker compose -p ifp-t45 -f services/query-api/checks/compose.lock.yaml down -v --rmi local

The full barrier case (query-api and systems-query on the stack, the holder killed) is L3, on
integration/phase-h.
"""
import asyncio, sys, time
sys.path.insert(0, "/app")
import psycopg
from app.algolock import AlgorithmLock
from ifp_common.errors import IfpError

B1, B2 = "b_" + "1" * 32, "b_" + "2" * 32

def creds(b):
    return {"build_id": b, "db": {"host": "db", "name": "serving", "user": "r_" + b[2:], "password": "pw-" + b[2:6]}}

async def main():
    async with await psycopg.AsyncConnection.connect(host="db", dbname="serving", user="serving_owner",
                                                     password="throw-away-t45", autocommit=True) as c:
        for b in (B1, B2):
            await c.execute(f'CREATE ROLE "r_{b[2:]}" LOGIN PASSWORD \'pw-{b[2:6]}\' NOSUPERUSER NOCREATEDB NOCREATEROLE')
    a = AlgorithmLock(cell="eu", wait_seconds=3)    # query-api
    s = AlgorithmLock(cell="eu", wait_seconds=3)    # systems-query, another build's reader
    held = await a.acquire(creds(B1))
    print("1 query-api holds the lock as an unprivileged reader in a read-only transaction: ok")
    t = time.monotonic()
    try:
        await s.acquire(creds(B2))
        print("FAIL second got the lock"); return 1
    except IfpError as e:
        waited = time.monotonic() - t
        assert e.status == 429 and e.code == "algorithm_busy" and 2.8 <= waited <= 4.5, (e.code, waited)
        print(f"2 systems-query waited {waited:.1f} s, then 429 algorithm_busy: ok")
    await held.release(confirmed=True, hold_until=0)
    held2 = await s.acquire(creds(B2))
    print("3 after the confirmed release the other instance gets it at once: ok")
    # the holder dies: its connection ends, PostgreSQL ends the transaction and the lock
    await held2.connection.close()
    held3 = await a.acquire(creds(B1))
    print("4 after the holder's connection is gone the lock is free: ok")
    other = AlgorithmLock(cell="us", wait_seconds=1)
    held4 = await other.acquire(creds(B2))
    print("5 another cell's key is another lock: ok")
    await held3.release(confirmed=True, hold_until=0); await held4.release(confirmed=True, hold_until=0)
    return 0

sys.exit(asyncio.run(main()))
