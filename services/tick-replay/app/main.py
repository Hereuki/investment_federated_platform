"""tick-replay: publishes synthetic ticks (docs/contracts/api/stream.md, section 5).

Started with: python -m ifp_common.serve app.main:app

Importing this module reads the settings, loads the generator of market.ticks and creates the
producer; /healthz answers 200 from then on, also while the broker cannot be reached (the
producer needs no broker to exist). In the background: the topic is created (tried again, 1 s
doubling to 10 s, for ever), then the replay runs. /readyz checks "kafka": the last send
succeeded. Nobody calls tick-replay: every other path answers 404. It writes no audit event.
"""

from app.startup import build_app

app = build_app()
