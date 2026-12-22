"""The keys audit-service holds (docs/contracts/tokens.md, 1.4; api/jobs.md, section 3).

    own/assertion.key        signs its calls to audit-anchor
    own/chain.key            the key of the hash chain; never in the database
    own/content-hash.key     the key of the content hashes of payloads
    own/payload-master.key   wraps the per-person keys
    public/keys.json         the public keys of the cell

All are read once, at start. A missing or unusable file stops the start with one plain line
that names the file and never its content.
"""

from __future__ import annotations

from dataclasses import dataclass

from ifp_common import keys as ifp_keys
from ifp_common.keys import KeyFileError, KeySet


@dataclass(frozen=True)
class ServiceKeys:
    chain: bytes
    content_hash: bytes
    payload_master: bytes
    keyset: KeySet

    def __repr__(self) -> str:  # never print key bytes
        return "ServiceKeys(<three secrets>, keyset)"


class KeysUnusable(SystemExit):
    """Stops the process: Python prints the message on stderr and exits with code 1."""


def load_service_keys(keys_dir: str) -> ServiceKeys:
    try:
        ifp_keys.load_private_key("assertion", keys_dir)  # read now, so that a bad file stops the start
        return ServiceKeys(
            chain=ifp_keys.load_secret("chain", keys_dir),
            content_hash=ifp_keys.load_secret("content-hash", keys_dir),
            payload_master=ifp_keys.load_secret("payload-master", keys_dir),
            keyset=KeySet.load(keys_dir),
        )
    except KeyFileError as error:
        raise KeysUnusable(f"audit-service cannot start: {error}") from None
