"""Habits report across stored sessions."""

from __future__ import annotations

import os

from session_health import fmt


def summarize(state, profile) -> dict:
    """The compact per-session record the report works from."""
    inside = state.input_tokens + state.cache_read + state.cache_write
    window = profile.context_window
    models = state.models or {}
    main_model = max(models, key=models.get) if models else "?"
    marker = profile.big_model_marker
    return {
        "source": state.source, "session_id": state.session_id,
        "project": os.path.basename(state.cwd or "") or "?",
        "start": state.first_ts, "end": state.last_ts,
        "duration": (state.last_ts - state.first_ts) if state.first_ts else 0,
        "model": main_model,
        "prompts": state.prompts, "calls": state.calls,
        "peak_context": state.peak_context,
        "peak_pct": state.peak_context / window if window else 0,
        "compactions": state.compactions, "cold_restarts": state.cold_restarts,
        "rebuilt_tokens": state.rebuilt_tokens,
        "cache_hit_share": (state.cache_read / inside) if inside else None,
        "cost_usd": (state.facts or {}).get("cost_usd"),
        "big_model": bool(marker and marker in main_model.lower()),
        "partial": bool(state.partial),
    }


def select(rows: list, cfg, include_all: bool, limit: int) -> list:
    if not include_all:
        rows = [r for r in rows if r["calls"] >= cfg.report_min_calls
                and r["project"] not in cfg.report_exclude_projects]
    return rows[:limit]


def render(rows: list, cfg) -> str:
    if not rows:
        return ("No session records yet. They appear as the status line runs, or run\n"
                "`session-health backfill --days 30` to build them from past logs.")
    from datetime import datetime
    out = ["Last %d sessions (newest first)" % len(rows), ""]
    head = "%-11s %-18s %-16s %7s %4s %9s %4s %4s %5s %8s" % (
        "when", "project", "model", "dur", "prm", "peak ctx", "cmp", "cold", "hit", "cost")
    out += [head, "-" * len(head)]
    for r in rows:
        when = datetime.fromtimestamp(r["end"]).strftime("%m-%d %H:%M") if r["end"] else "?"
        hit = "%d%%" % round(r["cache_hit_share"] * 100) if r["cache_hit_share"] is not None else "-"
        cost = "$%.2f" % r["cost_usd"] if isinstance(r["cost_usd"], (int, float)) else "-"
        out.append("%-11s %-18s %-16s %7s %4d %4s %3d%% %4d %4d %5s %8s" % (
            when, r["project"][:18], r["model"].replace("claude-", "")[:16], fmt.duration(r["duration"]),
            r["prompts"], fmt.tokens(r["peak_context"]), round(r["peak_pct"] * 100),
            r["compactions"], r["cold_restarts"], hit, cost))

    k = len(rows)
    cold = [r for r in rows if r["cold_restarts"]]
    high = [r for r in rows if r["peak_pct"] >= cfg.handoff_pct]
    compacted = [r for r in rows if r["compactions"]]
    hits = [r["cache_hit_share"] for r in rows if r["cache_hit_share"] is not None]
    costs = [r["cost_usd"] for r in rows if isinstance(r["cost_usd"], (int, float))]
    durations = sorted(r["duration"] for r in rows)
    out += ["", "Habits",
            "  median session length   %s, %d prompts on average" % (
                fmt.duration(durations[k // 2]), round(sum(r["prompts"] for r in rows) / k)),
            "  cold restarts           %d of %d sessions (%s tokens re-written)" % (
                len(cold), k, fmt.tokens(sum(r["rebuilt_tokens"] for r in rows))),
            "  peak context >= %d%%     %d sessions; compacted: %d" % (
                round(cfg.handoff_pct * 100), len(high), len(compacted))]
    if hits:
        out.append("  cache hit share         %d%% average" % round(100 * sum(hits) / len(hits)))
    out.append("  big-model sessions      %d of %d" % (sum(r["big_model"] for r in rows), k))
    if costs:
        out.append("  cost (as reported)      $%.2f total, $%.2f per session (%d with cost)" % (
            sum(costs), sum(costs) / len(costs), len(costs)))

    tips = []
    if len(cold) >= max(2, k // 4):
        tips.append("Sessions often resume on a cold cache. Before a long break, /compact or end "
                    "with a handoff note so the re-write on return is small.")
    if len(high) >= max(2, k // 4):
        tips.append("Many sessions run past %d%% context. Start fresh earlier with a short handoff "
                    "note." % round(cfg.handoff_pct * 100))
    if len(compacted) >= max(2, k // 5):
        tips.append("Compaction is frequent. Split work into smaller sessions instead.")
    if hits and sum(hits) / len(hits) < cfg.low_hit_share:
        tips.append("Cache hit share is low: avoid changing instructions or tools mid-session.")
    if tips:
        out += ["", "Suggestions"] + ["  - " + t for t in tips]
    return "\n".join(out)
