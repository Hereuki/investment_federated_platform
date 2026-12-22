# Test plan: ingest

full plan: docs/test-plans/ingest.md

## Unit cases (`tests/test_ingest_units.py`, the test stage)

Settings named when missing; another service name refused; the wall tag has no default
(empty, missing, unregistered, other cell, wrong kind); a row resident in the other region is
refused; the shape checks of holdings (range, scale, datatype); a `known_at` in the future is
`bad_time`; the load order of the real plans; a cycle is a defect; only this cell's walls; a
derived product weaker than its input and an internal product behind no wall without an
approval are refused (A6).

## Slice check (`compose.test.yaml`, `itest/check_slice.py`)

Holdings and factor exposures of M-EU-001 in record-db with walls {M-EU-001}, exposures on
2026-12-11 and 2026-12-18; exactly the five planted rejects; every batch done; a second run
loads nothing; as `ingest_writer` an UPDATE, a DELETE, an unknown wall, a wrong residency, a
row without walls and a write to `ctl.wall` are refused by the database; one opened and one
closed audit event per batch, `release.loaded` at each run, every call with an assertion.

## Not tested

ING cases of the full plan beyond these; catalog registration against a real catalog-api;
`manifest_mismatch`, `file_hash_mismatch` and a lost database during a batch.
