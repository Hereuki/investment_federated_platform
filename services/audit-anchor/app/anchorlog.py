"""The anchor file: one line per anchored chain hash, appended and never rewritten.

    <seq> <64 hex characters> <timestamp>\\n        for example
    4200 3b1f...2b1c 2026-12-21T09:16:00Z

Rules (docs/contracts/api/audit-service.md, section 9):
- The file is opened in append mode only. Nothing here truncates, rewrites or deletes it.
- A line is written whole and flushed to disk before the caller gets its answer.
- The sequence numbers only grow. The same number with the same hash again is answered with
  the line that is already there; with another hash it is a conflict.

The file is read again for every request, so what this service answers is what the file
holds, also when the file was changed behind its back. It is read piece by piece, so the
memory used does not grow with the file. A line that is not of the form above
(a torn write, a changed line) is never returned and never counts as "the last line"; the
number of such lines is reported.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass

LINE = re.compile(rb"^([1-9][0-9]{0,17}) ([0-9a-f]{64}) ([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)$")
HASH = re.compile(r"^[0-9a-f]{64}$")
TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
MAX_SEQ = 10**18 - 1
MAX_LINE_BYTES = 128
TAIL_BYTES = 4096
MAX_PLACES = 256

APPENDED = "appended"
SAME = "same"
OUT_OF_ORDER = "out_of_order"
CONFLICT = "conflict"


@dataclass(frozen=True)
class AnchorLine:
    seq: int
    hash: str
    anchored_at: str

    def text(self) -> str:
        return f"{self.seq} {self.hash} {self.anchored_at}"

    def as_item(self) -> dict:
        return {"seq": self.seq, "hash": self.hash, "anchored_at": self.anchored_at}


def parse_line(raw: bytes) -> AnchorLine | None:
    match = LINE.fullmatch(raw)
    if match is None:
        return None
    return AnchorLine(int(match.group(1)), match.group(2).decode("ascii"), match.group(3).decode("ascii"))


class AnchorLog:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._places: dict[int, int] = {}  # seq of a line a listing stopped at -> its byte position

    # ------------------------------------------------------------------ reading

    def _each(self, start: int = 0) -> Iterator[tuple[int, AnchorLine | None]]:
        """Every line in file order from the byte position `start` (the start of a line):
        (its byte position, the line), or (its byte position, None) for a line that is not
        well-formed. Read piece by piece: the memory used does not grow with the file, and a
        line of any length is never held whole."""
        try:
            handle = open(self.path, "rb")
        except FileNotFoundError:
            return
        with handle:
            handle.seek(start)
            position = start
            too_long = False  # inside a line longer than a line can be
            while True:
                raw = handle.readline(MAX_LINE_BYTES + 1)
                if not raw:
                    return
                at, position = position, position + len(raw)
                whole = raw.endswith(b"\n")
                if too_long:
                    too_long = not whole  # the rest of a line that was counted already
                    continue
                if not whole:
                    too_long = len(raw) > MAX_LINE_BYTES  # otherwise: a torn last line
                    if raw.strip():
                        yield at, None
                    continue
                line = parse_line(raw[:-1]) if len(raw) <= MAX_LINE_BYTES else None
                if line is not None:
                    yield at, line
                elif raw.strip():
                    yield at, None

    def lines(self) -> tuple[list[AnchorLine], int]:
        """Every well-formed line, in file order, and the number of lines that are not.
        Holds the whole file in memory: for tests and small files. The service uses
        summary(), last() and page()."""
        good: list[AnchorLine] = []
        bad = 0
        for _, line in self._each():
            if line is None:
                bad += 1
            else:
                good.append(line)
        return good, bad

    def summary(self) -> tuple[int, int, int]:
        """(well-formed lines, lines that are not, seq of the last well-formed line or 0)."""
        good = bad = last_seq = 0
        for _, line in self._each():
            if line is None:
                bad += 1
            else:
                good += 1
                last_seq = line.seq
        return good, bad, last_seq

    def _tail(self) -> tuple[AnchorLine | None, bool]:
        """The last well-formed line, and whether the file ends with a line end (an empty
        file counts as ending with one)."""
        try:
            size = os.path.getsize(self.path)
        except FileNotFoundError:
            return None, True
        if size == 0:
            return None, True
        with open(self.path, "rb") as handle:
            handle.seek(max(0, size - TAIL_BYTES))
            data = handle.read()
        ends_whole = data.endswith(b"\n")
        pieces = data.split(b"\n")
        if size > TAIL_BYTES:
            pieces = pieces[1:]  # the first piece may be the end of a longer line
        if not ends_whole:
            pieces = pieces[:-1]  # a torn last line
        for raw in reversed(pieces):
            line = parse_line(raw)
            if line is not None:
                return line, ends_whole
        if size > TAIL_BYTES:
            # No line in the last piece of the file: look through all of it.
            found = None
            for _, line in self._each():
                if line is not None:
                    found = line
            return found, ends_whole
        return None, ends_whole

    def last(self) -> AnchorLine | None:
        return self._tail()[0]

    def page(self, from_seq: int, limit: int) -> tuple[list[AnchorLine], int | None]:
        """The lines with seq >= from_seq, at most `limit`, and the seq to ask from next
        (None when there is no further line)."""
        last = self.last()
        if last is None or from_seq > last.seq:
            # The usual question of audit-service ("anything after my newest anchor?") is
            # answered from the end of the file, without reading all of it.
            return [], None
        items: list[AnchorLine] = []
        for at, line in self._each(self._known_start(from_seq)):
            if line is None or line.seq < from_seq:
                continue
            if len(items) == limit:
                self._remember(line.seq, at)
                return items, line.seq
            items.append(line)
        return items, None

    # A listing in pages would read the file from its start for every page. The place where
    # a page stopped is kept, so the next page goes on from there. The place is only used
    # when the file still holds, at exactly that place, the line the page stopped at;
    # otherwise the file is read from its start. A reader who starts at the first line and
    # follows next_cursor therefore gets what one pass over the whole file gives.

    def _remember(self, seq: int, at: int) -> None:
        with self._lock:
            self._places.pop(seq, None)
            self._places[seq] = at
            while len(self._places) > MAX_PLACES:
                self._places.pop(next(iter(self._places)))

    def _known_start(self, seq: int) -> int:
        with self._lock:
            at = self._places.get(seq)
        if at is None or at == 0:
            return 0
        try:
            with open(self.path, "rb") as handle:
                handle.seek(at - 1)
                before = handle.read(1)
                raw = handle.readline(MAX_LINE_BYTES + 1)
        except OSError:
            return 0
        line = parse_line(raw[:-1]) if raw.endswith(b"\n") and len(raw) <= MAX_LINE_BYTES else None
        return at if before == b"\n" and line is not None and line.seq == seq else 0

    # ------------------------------------------------------------------ appending

    def can_append(self) -> bool:
        """True if the file can be opened for appending (it is created empty if absent)."""
        try:
            descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
        except OSError:
            return False
        os.close(descriptor)
        return True

    def append(self, seq: int, hash_hex: str, anchored_at: str) -> tuple[str, AnchorLine | None]:
        """Append one line. Returns (APPENDED, the new line), (SAME, the line already there),
        (OUT_OF_ORDER, the last line) or (CONFLICT, the last line). Raises OSError when the
        file cannot be written; then nothing counts as anchored."""
        if isinstance(seq, bool) or not isinstance(seq, int) or not 1 <= seq <= MAX_SEQ:
            raise ValueError("seq is a whole number from 1")
        if not isinstance(hash_hex, str) or not HASH.fullmatch(hash_hex):
            raise ValueError("hash is 64 lower-case hex characters")
        if not isinstance(anchored_at, str) or not TIMESTAMP.fullmatch(anchored_at):
            raise ValueError("anchored_at is a timestamp")
        new = AnchorLine(seq, hash_hex, anchored_at)
        with self._lock:
            last, ends_whole = self._tail()
            if last is not None:
                if seq == last.seq:
                    return (SAME, last) if hash_hex == last.hash else (CONFLICT, last)
                if seq < last.seq:
                    return OUT_OF_ORDER, last
            data = (b"" if ends_whole else b"\n") + new.text().encode("ascii") + b"\n"
            descriptor = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
            try:
                written = os.write(descriptor, data)
                if written != len(data):
                    raise OSError("short write to the anchor file")
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
            return APPENDED, new
