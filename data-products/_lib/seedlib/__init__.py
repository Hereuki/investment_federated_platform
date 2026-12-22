"""seedlib: the helper package of the data-product generators.

A generator may import the standard library and this package, and nothing
else (docs/contracts/generated-layout.md, section 3.5). This package itself
uses the standard library only.

    seedlib.rng       repeatable numbers
    seedlib.dates     the demo date and the day lists
    seedlib.planted   the planted cases of docs/contracts/demo-world.md
    seedlib.standin   the invented stand-in taxonomies as plain lists
    seedlib.world     the issuers, instruments and prices all products share
    seedlib.landing   writing landing files
    seedlib.budget    the row budgets
    seedlib.runner    the entry point the seed-data and ref-publish jobs call
"""

from . import budget, dates, landing, planted, standin, world
from .rng import Stream

__all__ = ["Stream", "budget", "dates", "landing", "planted", "standin", "world"]

__version__ = "1.0.0"
