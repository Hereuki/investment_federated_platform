"""seed-data: write the synthetic landing files. Run with: python -m app

The same image runs as "ref-publish" (SEED_SCOPE=global, the GLOBAL data products) and as
"seed-data-<cell>" (SEED_SCOPE=cell, that cell's regional data products).

It runs the generator of each batch data product of the scope (docs/contracts/api/ingest.md,
part B), each into its own folder with its manifest last, then writes the completion marker
last of all. When the marker of the same scope, cell, seed and products is there, it skips.

Exit codes: 0 done or already complete; 1 a setting is missing or wrong (message of
ifp_common.settings), or a generator failed (its folder has no manifest); 2 the output could
not be written or belongs to another run (plain message on stderr).
"""

from __future__ import annotations

import sys

from ifp_common import settings as ifp_settings
from ifp_common.logging import log_event, setup_logging
from ifp_common.settings import BaseSettings
from pydantic import field_validator, model_validator

from app.landing import GeneratorFailed, SeedError, write_landing

IFP_SERVICE = "seed-data"
EXIT_GENERATOR_FAILED = 1
EXIT_NOT_WRITTEN = 2


class Settings(BaseSettings):
    # SEED_SCOPE: "global" (the GLOBAL data products) or "cell" (this cell's regional products).
    seed_scope: str
    # SEED_OUT_DIR: the landing root to write into (a mounted volume).
    seed_out_dir: str
    # SEED_VALUE: the fixed seed. The same seed gives the same bytes.
    seed_value: int

    @field_validator("ifp_service")
    @classmethod
    def _is_this_service(cls, value: str) -> str:
        # The image runs under two service names: seed-data and ref-publish.
        if value not in (IFP_SERVICE, "ref-publish"):
            raise ValueError(f"must be {IFP_SERVICE} or ref-publish for this image")
        return value

    @field_validator("seed_scope")
    @classmethod
    def _scope_is_known(cls, value: str) -> str:
        if value not in ("global", "cell"):
            raise ValueError("must be global or cell")
        return value

    @field_validator("seed_out_dir")
    @classmethod
    def _is_a_full_path(cls, value: str) -> str:
        if not value.startswith("/") or value.rstrip("/") == "":
            raise ValueError("must be a full path of a folder, and not /")
        return value

    @field_validator("seed_value")
    @classmethod
    def _seed_in_range(cls, value: int) -> int:
        if not 0 <= value < 2**63:
            raise ValueError("must be a whole number from 0 up")
        return value

    @model_validator(mode="after")
    def _scope_fits(self) -> "Settings":
        if self.seed_scope == "cell" and self.ifp_cell == "global":
            raise ValueError("SEED_SCOPE cell needs IFP_CELL eu or us")
        if self.seed_scope == "global" and self.ifp_cell != "global":
            raise ValueError("SEED_SCOPE global needs IFP_CELL global")
        return self


def _step(line: str) -> None:
    """One line of seedlib's runner: the first line as a log event, the rest (a traceback of a
    failed generator) as plain text on stderr."""
    first, _, rest = str(line).partition("\n")
    log_event("seed_data.step", step=first)
    if rest:
        print(rest, file=sys.stderr, flush=True)


def run(settings: Settings) -> int:
    if settings.seed_scope == "global":
        cell, region = None, None
    else:
        cell, region = settings.ifp_cell, settings.ifp_region
    try:
        outcome = write_landing(
            settings.seed_out_dir, settings.seed_scope, cell, settings.seed_value, region=region, log=_step
        )
    except SeedError as exc:
        log_event("seed_data.failed", "error", scope=settings.seed_scope)
        print(f"seed-data: {exc}", file=sys.stderr, flush=True)
        return EXIT_GENERATOR_FAILED if isinstance(exc, GeneratorFailed) else EXIT_NOT_WRITTEN
    log_event(
        "seed_data.already_complete" if outcome.skipped else "seed_data.done",
        scope=settings.seed_scope,
        seed=settings.seed_value,
        products=outcome.products,
        rows=outcome.rows,
    )
    return 0


def main() -> int:
    settings = ifp_settings.load(Settings)
    setup_logging()
    return run(settings)


if __name__ == "__main__":
    sys.exit(main())
