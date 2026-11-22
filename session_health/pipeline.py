"""One refresh of one session: the only place the layers meet.

    source.read() -> neutral events -> state.apply() -> store.save() -> source.profile()

Frontends call :func:`refresh` and then :func:`session_health.metrics.compute`.
"""

from __future__ import annotations


def refresh(source, store, ref, cfg, facts: dict | None = None, save: bool = True):
    """Bring a session's state up to date. Returns ``(state, profile)``."""
    state = store.load(ref)
    before = state.offset
    res = source.read(ref, state.offset, state.cursor, cfg.first_read_max_bytes)
    if res.restarted:
        cursor = state.cursor            # the adapter already rebuilt it during this read
        state = state.reset_keep_facts()
        state.cursor = cursor
    if res.partial:
        state.partial = True
    state.apply(res.events, source.default_cache_ttl, cfg)
    state.offset = res.offset
    if facts:
        state.facts = facts
    state.cwd = (facts or {}).get("cwd") or state.cwd or ref.cwd or res.cwd
    if save and (facts or state.offset != before or res.restarted):
        try:
            store.save(state)
        except OSError:
            pass                         # a read-only disk must not break the display
    model_id = (state.facts or {}).get("model_id") or (state.last or {}).get("model")
    return state, source.profile(model_id, state.facts or {}, state)
