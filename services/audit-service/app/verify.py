"""Checking the trail (docs/contracts/api/audit-service.md, sections 4.1, 5.5, 7 and 8).

Used by the command line (app/cli.py: the whole check), by the start (the last 1,000 events)
and by the look-up of one event ("chain_verified"). Nothing here writes.

Finding codes: chain_broken, seq_gap, anchor_mismatch, anchor_missing, anchor_lag,
unclosed_opened, closed_without_opened, payload_missing, payload_mismatch.

Keys of a finding beyond the contract's example:
    anchor_mismatch   "between": anchor_table_and_events | anchor_table_and_anchor_log |
                      anchor_log_and_events | anchor_log_lines (with "differs": repeated | order)
    anchor_missing    "missing_in": anchor_log | anchor_table
    payload_missing   "missing": payload | shares | subject_key
    payload_mismatch  "differs": content_hmac | ciphertext | content | erasure_without_event |
                      empty_share_of_a_kept_key | erasure_event_without_destroyed_key
"""

from __future__ import annotations

import datetime
from collections.abc import Iterable, Iterator

from ifp_common import clock, hashes

from app import crypto, eventtypes
from app.anchoring import ack_of
from app.store import MAX_SEQ

CHUNK = 500
# How long after the anchor period events may wait for their anchor before verify reports it.
# Also: how long a line of audit-anchor may wait for its row in aud.anchor.
LAG_GRACE_SECONDS = 30
# A line of audit-anchor beyond the newest event this check sees can only be an anchor
# written after the check began. Its time stamp must then be this close to the start of the
# check (both come from clocks of the same host; the time stamp has no fraction of a second).
AHEAD_GRACE_SECONDS = 5


def chain_event(row: dict) -> dict:
    """The object E the chain hash covers (4.1): every column but prev_hash and hash."""
    event = {key: row.get(key) for key in hashes.CHAIN_EVENT_KEYS}
    event["event_time"] = clock.ts(row["event_time"])
    return event


class ChainWalk:
    """Walks events in seq order and reports what does not hold: a missing seq (seq_gap), a
    hash that does not recompute or a prev_hash that is not the hash before (chain_broken)."""

    def __init__(self, chain_key: bytes, first_seq: int, expected_prev: bytes | None):
        self._key = chain_key
        self.next_seq = first_seq
        self._prev = expected_prev  # None: the hash before is not known (start of a range, after a gap)
        self.events = 0

    def feed(self, rows: Iterable[dict]) -> Iterator[dict]:
        for row in rows:
            if row["seq"] != self.next_seq:
                yield {"finding": "seq_gap", "seq": self.next_seq, "next_seq": row["seq"]}
                self._prev = None
            self.events += 1
            stored, prev = bytes(row["hash"]), bytes(row["prev_hash"])
            broken = self._prev is not None and not hashes.same(prev, self._prev)
            if not broken:
                try:
                    computed = hashes.chain_hash(self._key, prev, chain_event(row))
                except (TypeError, ValueError):
                    computed = ""
                broken = not hashes.same(computed, stored.hex())
            if broken:
                yield {"finding": "chain_broken", "seq": row["seq"], "event_id": row["event_id"]}
            self._prev = stored
            self.next_seq = row["seq"] + 1

    def finish(self, to_seq: int) -> Iterator[dict]:
        if self.next_seq <= to_seq:
            yield {"finding": "seq_gap", "seq": self.next_seq, "next_seq": None}


def chain_findings(rows: list[dict], chain_key: bytes, first_seq: int, expected_prev: bytes | None) -> Iterator[dict]:
    """The chain findings of one list of rows that should start at first_seq."""
    walk = ChainWalk(chain_key, first_seq, expected_prev)
    yield from walk.feed(rows)


def _age(row: dict, now) -> int:
    return max(0, int((now - row["event_time"]).total_seconds()))


def _pair_findings(tx, rows: list[dict], grace_seconds: int, now) -> Iterator[dict]:
    opened = [row for row in rows if row["event_type"] in eventtypes.OPENED_TYPES]
    if opened:
        closed = tx.closed_events_of([row["event_id"] for row in opened])
        for row in opened:
            if row["event_id"] not in closed and _age(row, now) >= grace_seconds:
                yield {"finding": "unclosed_opened", "seq": row["seq"], "event_id": row["event_id"],
                       "event_type": row["event_type"], "age_seconds": _age(row, now)}
    closing = [row for row in rows if row["event_type"] in eventtypes.OPENED_OF]
    if closing:
        found = tx.events_by_ids([row["pair_of"] for row in closing if row["pair_of"]])
        for row in closing:
            other = found.get(row["pair_of"]) if row["pair_of"] else None
            if other is None or other["event_type"] != eventtypes.OPENED_OF[row["event_type"]]:
                yield {"finding": "closed_without_opened", "seq": row["seq"], "event_id": row["event_id"],
                       "event_type": row["event_type"]}


def _payload_findings(tx, rows: list[dict], keys, deep: bool) -> Iterator[dict]:
    refs = [(row, ref) for row in rows for ref in row["payload_refs"]]
    if not refs:
        return
    payload_ids = [ref["payload_id"] for _, ref in refs]
    # Without content: a payload can be 1 MiB, and this command also runs inside the
    # container of the service. --deep loads the content of one payload at a time.
    stored = {payload["payload_id"]: payload for payload in tx.payload_heads(payload_ids)}
    shares: dict[str, dict[str, crypto.Wrapped]] = {}
    for share in tx.shares_of(payload_ids):
        shares.setdefault(share["payload_id"], {})[share["subject_id"]] = crypto.Wrapped(
            bytes(share["wrapped_share"]), bytes(share["nonce"]))
    key_rows = tx.subject_keys(sorted({subject for per in shares.values() for subject in per}))
    # A destroyed key must be backed by the erasure.done event that records it: the same
    # subject and the same approval. Without that check, deleting a key row or setting it to
    # NULL by hand would make payloads unreadable and look like an erasure.
    destroyed = sorted(subject for subject, key_row in key_rows.items() if key_row["wrapped_key"] is None)
    recorded = {(event["subject_id"], event["approval_id"]) for event in tx.erasures_of(destroyed)} if destroyed else set()
    backed = {subject for subject in destroyed if (subject, key_rows[subject]["destroy_approval_id"]) in recorded}
    for row, ref in refs:
        where = {"seq": row["seq"], "event_id": row["event_id"], "payload_id": ref["payload_id"]}
        payload = stored.get(ref["payload_id"])
        if payload is None:
            yield {"finding": "payload_missing", **where, "missing": "payload"}
            continue
        own = shares.get(ref["payload_id"])
        if not own:
            yield {"finding": "payload_missing", **where, "missing": "shares"}
            continue
        if payload["event_id"] != row["event_id"] or not hashes.same(payload["content_hmac"], ref.get("content_hmac")):
            yield {"finding": "payload_mismatch", **where, "differs": "content_hmac"}
            continue
        problem = None
        for subject, wrapped in sorted(own.items()):
            key_row = key_rows.get(subject)
            if key_row is None:
                problem = {"finding": "payload_missing", **where, "missing": "subject_key"}
            elif key_row["wrapped_key"] is None:
                if subject not in backed:
                    problem = {"finding": "payload_mismatch", **where, "differs": "erasure_without_event"}
            elif len(wrapped.data) == 0:
                # An empty share is written only for a subject whose key was destroyed before.
                problem = {"finding": "payload_mismatch", **where, "differs": "empty_share_of_a_kept_key"}
            if problem is not None:
                break
        if problem is not None:
            yield problem
            continue
        if not deep:
            continue
        subject_keys: dict[str, bytes | None] = {}
        readable = True
        for subject, wrapped in own.items():
            key_row = key_rows.get(subject)
            if key_row is None or key_row["wrapped_key"] is None or len(wrapped.data) == 0:
                readable = False  # erased: unreadable by design, not a finding
                break
            try:
                subject_keys[subject] = crypto.open_subject_key(
                    keys.payload_master, subject, crypto.Wrapped(bytes(key_row["wrapped_key"]), bytes(key_row["nonce"])))
            except crypto.Unreadable:
                subject_keys[subject] = None
        if not readable:
            continue
        content = next(iter(tx.payloads([ref["payload_id"]])), None)
        if content is None:
            yield {"finding": "payload_missing", **where, "missing": "payload"}
            continue
        try:
            if any(key is None for key in subject_keys.values()):
                raise crypto.Unreadable("damaged")
            data = crypto.open_payload(ref["payload_id"], bytes(content["ciphertext"]), bytes(content["nonce"]),
                                       own, subject_keys)
        except crypto.Unreadable:
            yield {"finding": "payload_mismatch", **where, "differs": "ciphertext"}
            continue
        if not hashes.same(crypto.content_hmac(keys.content_hash, data), payload["content_hmac"]):
            yield {"finding": "payload_mismatch", **where, "differs": "content"}
        del content, data


def _erasure_findings(tx, rows: list[dict]) -> Iterator[dict]:
    """The other direction: an erasure.done event whose key is still there (or whose key row
    is gone, or names another approval). The event says "destroyed"; the table does not."""
    done = [row for row in rows if row["event_type"] == "erasure.done"]
    if not done:
        return
    subjects = sorted({row["fields"].get("subject_id") for row in done if isinstance(row["fields"].get("subject_id"), str)})
    key_rows = tx.subject_keys(subjects) if subjects else {}
    for row in done:
        key_row = key_rows.get(row["fields"].get("subject_id"))
        if key_row is None or key_row["wrapped_key"] is not None \
                or key_row["destroy_approval_id"] != row["fields"].get("approval_id"):
            yield {"finding": "payload_mismatch", "seq": row["seq"], "event_id": row["event_id"],
                   "differs": "erasure_event_without_destroyed_key"}


def _young(line: dict, now, seconds: int) -> bool:
    """True if audit-anchor wrote this line less than `seconds` before or after `now`."""
    try:
        written = datetime.datetime.strptime(line["anchored_at"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc)
    except (KeyError, TypeError, ValueError):
        return False
    return abs((now - written).total_seconds()) < seconds


def _anchor_findings(tx, first: int, last: int, head_seq: int, keeper: list[dict] | None, open_end: bool,
                     now) -> tuple[list[dict], int]:
    """aud.anchor against the events, and against the lines audit-anchor returned.
    `keeper` is None when audit-anchor could not be asked. `open_end`: the range reaches the
    head, so rows of aud.anchor and lines of audit-anchor beyond the newest event are
    looked at too (events that were anchored and then removed).

    A line of audit-anchor is compared whole (position, hash, time stamp) with the "ack" the
    row keeps, and the lines must come in rising order, each position once."""
    findings: list[dict] = []
    rows = tx.anchors(first, MAX_SEQ if open_end else last)
    events = tx.events_by_seqs([row["seq"] for row in rows]) if rows else {}
    by_seq = {row["seq"]: row for row in rows}
    for row in rows:
        event = events.get(row["seq"])
        if event is None or not hashes.same(bytes(event["hash"]), bytes(row["hash"])):
            findings.append({"finding": "anchor_mismatch", "seq": row["seq"], "between": "anchor_table_and_events"})
    if keeper is None:
        findings.append({"finding": "anchor_lag", "anchor_reachable": False})
        return findings, len(rows)

    seen: set[int] = set()
    differ: set[int] = set()       # positions where a line is not what the row acknowledged
    disorder: list[dict] = []
    extra: dict[int, dict] = {}    # lines without a row: position -> the first such line
    highest = 0
    for line in keeper:
        seq = line["seq"]
        if seq < first or (not open_end and seq > last):
            continue
        if seq in seen:
            disorder.append({"finding": "anchor_mismatch", "seq": seq, "between": "anchor_log_lines",
                             "differs": "repeated"})
        elif seq < highest:
            disorder.append({"finding": "anchor_mismatch", "seq": seq, "between": "anchor_log_lines",
                             "differs": "order"})
        seen.add(seq)
        highest = max(highest, seq)
        row = by_seq.get(seq)
        if row is None:
            extra.setdefault(seq, line)
        elif not hashes.same(line["hash"], bytes(row["hash"]).hex()) or not hashes.same(ack_of(line), row["ack"]):
            differ.add(seq)
    for row in rows:
        if row["seq"] not in seen:
            findings.append({"finding": "anchor_missing", "seq": row["seq"], "missing_in": "anchor_log"})
        elif row["seq"] in differ:
            findings.append({"finding": "anchor_mismatch", "seq": row["seq"], "between": "anchor_table_and_anchor_log"})
    findings.extend(disorder)
    extra_events = tx.events_by_seqs(sorted(extra)) if extra else {}
    for seq in sorted(extra):
        line, event = extra[seq], extra_events.get(seq)
        if event is not None:
            if not hashes.same(bytes(event["hash"]).hex(), line["hash"]):
                # Compared whatever the age of the line: the trail holds another event there.
                findings.append({"finding": "anchor_mismatch", "seq": seq, "between": "anchor_log_and_events"})
            elif not _young(line, now, LAG_GRACE_SECONDS):
                # The row is being committed, or the next anchoring round writes it
                # (app/anchoring.py). After the grace period it is missing.
                findings.append({"finding": "anchor_missing", "seq": seq, "missing_in": "anchor_table"})
        elif seq > head_seq and _young(line, now, AHEAD_GRACE_SECONDS):
            pass  # an anchor written after this check fixed its view of the trail
        else:
            findings.append({"finding": "anchor_mismatch", "seq": seq, "between": "anchor_log_and_events"})
    return findings, len(rows)


def _lag_finding(tx, head_seq: int, settings, now) -> dict | None:
    """Events that wait for their anchor longer than the anchor period allows: the oldest
    waiting event is older than the period plus the grace, or more than twice the event
    count (plus 10) are waiting and the oldest of them has waited longer than the grace.
    A burst of events alone is not a lag: the count rule also needs the age."""
    last = tx.last_anchor()
    anchored_seq = last["seq"] if last is not None else 0
    pending = tx.first_real_event_after(anchored_seq)
    if pending is None:
        return None
    age = _age(pending, now)
    behind = head_seq - anchored_seq
    if age > settings.audit_anchor_every_seconds + LAG_GRACE_SECONDS \
            or (behind > 2 * settings.audit_anchor_every_events + 10 and age > LAG_GRACE_SECONDS):
        return {"finding": "anchor_lag", "anchor_reachable": True, "anchored_seq": anchored_seq,
                "head_seq": head_seq, "events_behind": behind, "age_seconds": age}
    return None


def verify_trail(tx, keys, settings, *, from_seq: int | None = None, to_seq: int | None = None, deep: bool = False,
                 keeper=None, now=None) -> tuple[list[dict], dict]:
    """The whole check of section 8 over one range. Returns (findings, summary).

    `tx` is one read transaction of the store, so the check sees one state of the trail.
    `keeper`: the lines audit-anchor returned ({"seq", "hash", "anchored_at"}), or None when
    it could not be asked; that is reported as anchor_lag with anchor_reachable false. It may
    be a function that fetches them: it is called after the state of the trail is fixed, so a
    line can be newer than that state (then it is "in flight") but never older.
    """
    now = now or clock.now()
    head_seq, _ = tx.tail()
    if callable(keeper):
        keeper = keeper()
    first = max(1, from_seq or 1)
    last = head_seq if to_seq is None else min(to_seq, head_seq)
    findings: list[dict] = []
    events = 0
    if last >= first:
        if first == 1:
            expected_prev: bytes | None = hashes.ZERO_HASH
        else:
            before = tx.event_by_seq(first - 1)
            expected_prev = bytes(before["hash"]) if before is not None else None
        walk = ChainWalk(keys.chain, first, expected_prev)
        start = first
        while start <= last:
            end = min(last, start + CHUNK - 1)
            rows = tx.events(start, end)
            findings.extend(walk.feed(rows))
            findings.extend(_pair_findings(tx, rows, settings.audit_open_grace_seconds, now))
            findings.extend(_payload_findings(tx, rows, keys, deep))
            findings.extend(_erasure_findings(tx, rows))
            start = end + 1
        findings.extend(walk.finish(last))
        events = walk.events
    anchor_findings, anchors = _anchor_findings(tx, first, max(last, first - 1), head_seq, keeper,
                                                to_seq is None, now)
    findings.extend(anchor_findings)
    if last == head_seq and head_seq > 0 and keeper is not None:
        lag = _lag_finding(tx, head_seq, settings, now)
        if lag is not None:
            findings.append(lag)
    summary = {"summary": True, "from_seq": first, "to_seq": last, "events": events, "anchors": anchors,
               "findings": len(findings), "result": "intact" if not findings else "broken"}
    return findings, summary
