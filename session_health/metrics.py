"""Metrics and hints: the vendor-neutral core.

``compute(state, profile, now, cfg)`` returns a plain dict that every frontend
renders (and that ``detail --json`` prints). It knows nothing about any
particular tool: model facts come from the adapter's :class:`ModelProfile`,
live facts (cost, rate limits) from ``state.facts``.
"""

from __future__ import annotations

from session_health import fmt
from session_health.events import ModelProfile

#: Bump when a field in compute()'s result changes meaning or is removed.
METRICS_VERSION = 1


def compute(state, profile: ModelProfile, now: float, cfg) -> dict:
    last = state.last or {}
    facts = state.facts or {}
    ttl = profile.cache_ttl
    window = profile.context_window

    ctx = last.get("context", 0)
    live_ctx = facts.get("context_tokens")
    if isinstance(live_ctx, int) and live_ctx > 0 and (facts.get("at") or 0) >= (last.get("ts") or 0):
        ctx = live_ctx                                 # the host's number is fresher
    pct = ctx / window if window else 0.0
    compact_at = int(window * profile.autocompact_fraction) if profile.autocompact_fraction else None

    idle = (now - last["ts"]) if last.get("ts") else None
    warm = None if idle is None else idle <= ttl

    inside = state.input_tokens + state.cache_read + state.cache_write
    hit = (state.cache_read / inside) if inside else None

    # Context growth per prompt, and the prompts left before auto-compaction.
    sizes = list(state.prompt_context) + ([ctx] if ctx else [])
    deltas = [b - a for a, b in zip(sizes, sizes[1:]) if b > a][-cfg.growth_window:]
    growth = (sum(deltas) / len(deltas)) if len(deltas) >= 2 else None
    prompts_left = None
    if growth and compact_at:
        prompts_left = max(0, int((compact_at - ctx) / growth))

    age = (now - state.first_ts) if state.first_ts else None
    cost = facts.get("cost_usd")
    burn = cost / (age / 3600) if isinstance(cost, (int, float)) and age and age > 600 else None

    m = {
        "metrics_version": METRICS_VERSION,
        "source": state.source, "session_id": state.session_id, "cwd": state.cwd,
        "model": facts.get("model_name") or last.get("model"),
        "model_id": facts.get("model_id") or last.get("model"),
        "context_tokens": ctx, "context_window": window, "context_pct": pct,
        "compact_at": compact_at,
        "cache_ttl": ttl, "idle_seconds": idle, "warm": warm,
        "warm_seconds_left": (ttl - idle) if warm else None,
        "last_cache_read": last.get("cache_read"), "last_cache_write": last.get("cache_write"),
        "last_rebuild": bool(last.get("rebuild")), "last_gap_seconds": last.get("gap"),
        "rewrite_cost_ratio": _rewrite_ratio(profile),
        "cache_hit_share": hit, "growth_per_prompt": growth, "prompts_left": prompts_left,
        "prompts": state.prompts, "calls": state.calls, "age_seconds": age,
        "compactions": state.compactions, "cold_restarts": state.cold_restarts,
        "rebuilt_tokens": state.rebuilt_tokens, "peak_context": state.peak_context,
        "cost_usd": cost, "cost_per_hour": burn,
        "rate_limit_pct": facts.get("rate_limit_pct"),
        "rate_limit_resets_at": facts.get("rate_limit_resets_at"),
        "partial": bool(state.partial),
    }
    m["hints"] = hints(m, state, profile, cfg)
    return m


def _rewrite_ratio(profile: ModelProfile) -> float | None:
    if profile.cache_write_cost and profile.cache_read_cost:
        return profile.cache_write_cost / profile.cache_read_cost
    return None


# -- Hints ------------------------------------------------------------------
# Each rule gets (metrics, state, profile, cfg) and returns one short line or None.
# RULES is in priority order: the status line shows the first that fires.

def _cold_cache(m, state, profile, cfg):
    if m["warm"] is False and m["context_tokens"] >= cfg.cold_big_context:
        ratio = m["rewrite_cost_ratio"]
        cost = (" (~%d× a cached read)" % round(ratio)) if ratio else ""
        return ("cold cache: next msg re-writes %s%s; /compact or /clear first if changing task"
                % (fmt.tokens(m["context_tokens"]), cost))


def _handoff(m, state, profile, cfg):
    if m["context_pct"] >= cfg.handoff_pct:
        return "context %d%%: write a handoff note and start a fresh session" % round(m["context_pct"] * 100)


def _rate_limit(m, state, profile, cfg):
    pct = m["rate_limit_pct"]
    if isinstance(pct, (int, float)) and pct >= cfg.rate_limit_warn_pct:
        return "rate limit at %d%%: prefer small asks or a lighter model" % pct


def _near_compaction(m, state, profile, cfg):
    left = m["prompts_left"]
    if left is not None and left <= cfg.few_prompts_left:
        return "~%d prompts to auto-compact: /compact now at a clean point" % left


def _many_compactions(m, state, profile, cfg):
    if m["compactions"] >= cfg.many_compactions:
        return "compacted %d×: start fresh with a handoff note" % m["compactions"]


def _just_rebuilt(m, state, profile, cfg):
    if m["last_rebuild"]:
        return "last turn rebuilt %s of cache after %s idle" % (
            fmt.tokens(m["last_cache_write"]), fmt.duration(m["last_gap_seconds"]))


def _big_model_small_replies(m, state, profile, cfg):
    marker = profile.big_model_marker            # only adapters that name a big tier enable this
    recent = state.recent_outputs or []
    if not marker or len(recent) < cfg.big_model_min_calls:
        return None
    if all(marker in (model or "").lower() for model, _ in recent):
        avg = sum(out for _, out in recent) / len(recent)
        if avg < cfg.big_model_small_output:
            return "%s on small replies (avg %d tok): a lighter model may do" % (marker.capitalize(), avg)


def _low_hit_share(m, state, profile, cfg):
    hit = m["cache_hit_share"]
    if hit is not None and m["calls"] >= cfg.low_hit_min_calls and hit < cfg.low_hit_share:
        return "cache hit only %d%%: context keeps changing?" % round(hit * 100)


RULES = (_cold_cache, _handoff, _rate_limit, _near_compaction, _many_compactions,
         _just_rebuilt, _big_model_small_replies, _low_hit_share)


def hints(m, state, profile, cfg) -> list:
    return [h for h in (rule(m, state, profile, cfg) for rule in RULES) if h]
