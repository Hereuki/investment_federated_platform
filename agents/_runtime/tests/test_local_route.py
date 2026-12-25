"""Guided mode with the real local model (branch 28 feat/access-local-model): the runtime's
waiting times against the gateway's local route.

The gateway bounds a whole step on the llama route, its one repair attempt included, by
LOCAL_TIMEOUT_SECONDS (300 s by default; services/llm-gateway/app/llama.py). The runtime must
wait longer than that for a step, or it would give up on an answer the model is still writing;
and a guided run (operations, one hand-back, one step) must fit in the run's own time limit
(AGENT_RUN_TIMEOUT_SECONDS) and in ask-service's TURN_TIMEOUT_SECONDS (540 s by default).
The measured answer times are recorded at integration (LLC-05, LLC-10).
"""

from __future__ import annotations

from app import callees

GATEWAY_LOCAL_TIMEOUT_SECONDS = 300  # api/llm-gateway.md, section 3: LOCAL_TIMEOUT_SECONDS
ASK_TURN_TIMEOUT_SECONDS = 540  # api/ask-service.md, section 3: TURN_TIMEOUT_SECONDS


def test_a_step_is_awaited_longer_than_the_gateway_lets_the_local_model_write():
    assert callees.STEP_TIMEOUT_SECONDS > GATEWAY_LOCAL_TIMEOUT_SECONDS


def test_a_guided_run_fits_the_run_and_turn_limits(env):
    from app.config import load_settings

    settings = load_settings()
    # One step (the answer) after the operations, which the query API answers within its own 20 s.
    guided_max_operations = 4  # agent_guided_max_operations, policy/caps.yaml (branch 45)
    one_step_and_operations = callees.STEP_TIMEOUT_SECONDS + guided_max_operations * 20
    assert one_step_and_operations <= settings.agent_run_timeout_seconds <= ASK_TURN_TIMEOUT_SECONDS


def test_the_guided_hand_back_comes_before_the_one_step():
    """Guided mode hands every envelope back before its only step (the gateway refuses a later
    hand-back), so the local model writes from all of them at once."""
    import inspect

    from app.worker import Run

    source = inspect.getsource(Run.guided)
    assert source.index("hand_back") < source.index("self.step()")
    assert source.count("self.step()") == 1
