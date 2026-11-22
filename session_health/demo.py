"""Synthetic sessions for screenshots and the README image. No real data.

``session-health demo`` prints the status line for a few made-up situations;
``session-health herdr --demo`` feeds the herdr panel the same sessions.
"""

from __future__ import annotations

from session_health.events import ModelProfile, Prompt, Turn
from session_health.metrics import compute
from session_health.state import SessionState

T0 = 1_767_261_600.0   # 2026-01-01 10:00 UTC, a fixed point so output is stable

#: name -> (context per prompt step, prompts, idle minutes after the last reply, cost, rate %)
SCENARIOS = {
    "cold":      (21_000, 9, 95, 7.40, 12),
    "warm":      (14_000, 12, 9, 4.82, 31),
    "near-full": (53_000, 13, 2, 18.65, 64),
}

PROFILE = ModelProfile(context_window=1_000_000, cache_ttl=3600, autocompact_fraction=0.835,
                       cache_write_cost=2.0, cache_read_cost=0.1, big_model_marker="opus")


def build(name: str, cfg):
    step, prompts, idle_min, cost, rate = SCENARIOS[name]
    state = SessionState("demo", "demo-" + name, None)
    state.cwd = "/home/you/projects/demo-app"
    ctx, ts, events = 18_000, T0, []
    for i in range(prompts):
        events.append(Prompt(ts))
        ctx += step
        for j in range(4):                       # a few tool-use calls per prompt
            ts += 40
            events.append(Turn(ts, "claude-opus-demo", 6, 900, cache_read=ctx - 1200, cache_write=1200))
        ts += 240
    if name == "warm":                           # one earlier cold restart, for the counters
        state.cold_restarts, state.rebuilt_tokens = 1, 96_000
    state.apply(events, PROFILE.cache_ttl, cfg)
    state.facts = {"cost_usd": cost, "context_window": PROFILE.context_window, "model_id": "claude-opus-demo",
                   "model_name": "Opus (demo)", "rate_limit_pct": rate, "at": 0}
    now = state.last_ts + idle_min * 60
    return compute(state, PROFILE, now, cfg)
