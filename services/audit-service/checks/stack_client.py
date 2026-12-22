"""The test client of checks/stack.sh. It is not part of any image: stack.sh sends this file
to "python -" inside a running container and names one of four parts.

    scope     inside audit-service    which wall scope a session token may name here
    mint      inside session-service  a session token for one turn, signed with own/session.key
    question  inside ask-service      writes question.received, files a refusal for it and
                                      reads the receipt again
    anchored  inside audit-service    waits until audit-anchor holds the chain's hash at or
                                      after a given position (python -m app.cli head --ask-anchor)

Each part prints "name=value" lines to stdout. Exit code 0: done. Exit code 1: the check
does not hold; the reason is one plain sentence on stderr. Nothing here reads a key that the
container it runs in does not hold already.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid

QUESTION = "Slice check of audit-service: this question was written by services/audit-service/checks/stack.sh."


class Failed(Exception):
    pass


def say(**values) -> None:
    for name, value in values.items():
        sys.stdout.write(f"{name}={value}\n")
    sys.stdout.flush()


def need(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        raise Failed(f"The setting {name} is missing.")
    return value


# ------------------------------------------------------------------ scope (audit-service)


def scope() -> None:
    from ifp_common.errors import IfpError
    from ifp_common.walls import default_scopes

    cell = need("IFP_CELL")
    wanted = os.environ.get("CHECK_WALL_SCOPE", "")
    try:
        scopes = default_scopes()
    except IfpError as error:
        raise Failed(f"The policy data of this image cannot be used: {error}") from None
    usable = [scopes.get(scope_id) for scope_id in scopes.ids()]
    usable = [one for one in usable if one.cell == cell and not one.all_walls]
    if wanted:
        usable = [one for one in usable if one.id == wanted]
    if not usable:
        registered = ", ".join(scopes.ids()) or "none"
        if wanted:
            raise Failed(f"The policy data in the audit-service image does not register the wall scope {wanted} "
                         f"for cell {cell} (registered: {registered}).")
        raise Failed(
            f"The policy data in the audit-service image registers no wall scope of cell {cell} "
            f"(registered: {registered}). audit-service refuses every session token with 401 session_invalid "
            "until its image holds the generated policy data."
        )
    chosen = next((one for one in usable if one.id == f"{cell}-public"), usable[0])
    say(scope_id=chosen.id, walls=",".join(chosen.token_walls()))


# ------------------------------------------------------------------ mint (session-service)


def mint() -> None:
    from ifp_common import ids
    from ifp_common.session import sign_session_token
    from ifp_common.walls import REGION_OF_CELL, WallScopes

    cell = need("IFP_CELL")
    scope_id = need("CHECK_SCOPE_ID")
    walls = [wall for wall in os.environ.get("CHECK_WALLS", "").split(",") if wall]
    # The registered scope as audit-service told it: the token names exactly that one.
    registry = WallScopes.from_policy_data({
        "walls": {wall: {"cell": cell} for wall in walls},
        "wall_scopes": {scope_id: {"cell": cell, "slug": scope_id[len(cell) + 1:],
                                   "region": REGION_OF_CELL[cell], "walls": walls}},
    })
    now = int(time.time())
    sid = ids.new_id("ses")
    claims = {
        "region": REGION_OF_CELL[cell], "aud": ["audit-service"], "sid": sid, "kind": "agent",
        "sub": f"person:{uuid.uuid4()}", "sub_type": "person", "roles": ["slice-check"],
        "agent": "risk", "projection": None, "contract": "risk", "holder": "agent-slice-check",
        "wall_scope": scope_id, "purpose": "answer_question",
        "run": ids.new_id("run"), "cnv": ids.new_id("cnv"), "trn": ids.new_id("trn"), "qh": None,
        "tp": {"mode": "latest"},
        "flags": {"steward": False, "oversight": False, "aggregate_only": False, "all_walls_basis": None,
                  "approval_id": None, "all_walls_exp": None},
        "pdi": "slice-check", "iat": now, "nbf": now, "exp": now + 300,
    }
    try:
        token = sign_session_token(claims, scopes=registry)
    except Exception as error:  # a missing key file, a claim the library refuses
        raise Failed(f"session-service could not sign a session token: {error}") from None
    say(token=token)


# ------------------------------------------------------------------ question (ask-service)


def _refusal(response) -> str:
    try:
        code = response.json()["error"]["code"]
    except Exception:
        code = "no error code in the body"
    return f"{response.status_code} {code}"


def question() -> None:
    import httpx
    from ifp_common.assertion import AssertionSigner

    token = need("CHECK_TOKEN")
    cell = need("IFP_CELL")
    url = os.environ.get("CHECK_AUDIT_URL") or os.environ.get("AUDIT_URL") or f"http://audit-service-{cell}:8000"
    signer = AssertionSigner.from_env()

    def call(client, method: str, path: str, body=None):
        headers = {"X-IFP-Assertion": signer.make("audit-service", method, path),
                   "Authorization": "Bearer " + token}
        try:
            return client.request(method, path, headers=headers, json=body)
        except httpx.HTTPError as error:
            raise Failed(f"audit-service did not answer at {url}: {type(error).__name__}") from None

    with httpx.Client(base_url=url, timeout=30.0, trust_env=False) as client:
        asked = call(client, "POST", "/v1/events", {
            "event_type": "question.received",
            "fields": {"agent": "risk", "routed": True, "time_mode": "latest", "seq": 1},
            "payloads": [{"kind": "question", "text": QUESTION}],
        })
        if asked.status_code != 201:
            raise Failed(f"question.received was refused: {_refusal(asked)}")
        event = asked.json()
        say(question="ok", event_id=event["event_id"], seq=event["seq"])

        filed = call(client, "POST", "/v1/answers", {
            "question_ref": event["event_id"], "outcome": "refused", "reason_code": "model_refused",
            "answer": {"text": "", "citations": []}, "envelopes": [],
        })
        if filed.status_code != 201:
            raise Failed(f"filing the refusal for the question was refused: {_refusal(filed)}")
        first = filed.json()
        again = call(client, "GET", f"/v1/receipts/{first['answer_ref']}")
        if again.status_code != 200:
            raise Failed(f"the receipt could not be read: {_refusal(again)}")
        receipt = again.json()
        same = all(receipt.get(name) == first.get(name) for name in
                   ("answer_ref", "question_ref", "seq", "event_time", "chain_hash", "answer_hmac", "envelope_ids"))
        chain_hash = receipt.get("chain_hash")
        if not same or receipt.get("question_ref") != event["event_id"]:
            raise Failed("the receipt read again is not the receipt handed out when the answer was filed")
        if not (isinstance(chain_hash, str) and len(chain_hash) == 64 and receipt["seq"] > event["seq"]):
            raise Failed("the receipt names no chain position after the question")
        say(receipt="ok", answer_ref=receipt["answer_ref"], answer_seq=receipt["seq"], chain_hash=chain_hash)


# ------------------------------------------------------------------ anchored (audit-service)


def anchored() -> None:
    wanted = os.environ.get("CHECK_SEQ", "")  # empty: the event before the newest one, or newer
    seq = int(wanted) if wanted else None
    wait = float(os.environ.get("CHECK_WAIT_SECONDS", "180"))
    started = time.monotonic()
    last = "the command did not run"
    while True:
        done = subprocess.run([sys.executable, "-m", "app.cli", "head", "--ask-anchor"], cwd="/app",
                              capture_output=True, text=True, timeout=120)
        if done.returncode == 0:
            head = json.loads(done.stdout)
            line = head.get("anchor_log")
            if seq is None:
                # With nothing left to anchor the newest event is anchor.written, and the last
                # anchor is the event before it.
                seq = max(1, head["seq"] - 1)
            if not head.get("anchor_log_reachable"):
                last = "audit-anchor could not be asked"
            elif line is None:
                last = "audit-anchor keeps no line yet"
            elif head.get("anchor_log_in_chain") is not True:
                # A hash the chain does not hold never becomes right by waiting.
                raise Failed(f"audit-anchor returns a hash for position {line['seq']} that the chain does not hold there")
            elif line["seq"] < seq:
                last = f"the last line of audit-anchor is position {line['seq']}, the chain is at {head['seq']}"
            else:
                say(anchor_seq=line["seq"], anchor_hash=line["hash"], head_seq=head["seq"],
                    waited=int(time.monotonic() - started))
                return
        else:
            last = f"head ended with exit code {done.returncode}: {done.stderr.strip()[-200:]}"
        if time.monotonic() - started > wait:
            raise Failed(f"After {int(wait)} seconds: {last}.")
        time.sleep(2.0)


PARTS = {"scope": scope, "mint": mint, "question": question, "anchored": anchored}


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[1] not in PARTS:
        sys.stderr.write("One part is named: scope, mint, question or anchored.\n")
        return 1
    try:
        PARTS[argv[1]]()
    except Failed as failed:
        sys.stderr.write(f"{failed}\n")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
