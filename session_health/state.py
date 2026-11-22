"""Running session state and where it is stored.

A :class:`SessionState` holds the totals for one session plus the byte offset
already parsed, so each refresh only reads lines appended since the last one.
It is updated from neutral events only; the adapter's own bookkeeping (for
example its de-duplication keys) rides along untouched in ``cursor``.
"""

from __future__ import annotations

import json
import os
import time

from session_health.events import Compaction, Prompt, Turn

SCHEMA = 3


class SessionState:
    FIELDS = ("source", "session_id", "path", "cwd", "offset", "partial", "cursor",
              "first_ts", "last_ts", "calls", "prompts", "compactions",
              "input_tokens", "output_tokens", "cache_read", "cache_write",
              "peak_context", "last", "cache_ttl", "cold_restarts", "rebuilt_tokens",
              "prompt_context", "recent_outputs", "models", "facts", "updated")

    def __init__(self, source: str, session_id: str, path: str | None):
        self.source, self.session_id, self.path = source, session_id, path
        self.cwd = None
        self.offset = 0
        self.partial = False             # True if the first read started mid-file
        self.cursor = {}                 # adapter-private, opaque to the core
        self.first_ts = self.last_ts = None
        self.calls = self.prompts = self.compactions = 0
        self.input_tokens = self.output_tokens = self.cache_read = self.cache_write = 0
        self.peak_context = 0
        self.last = None                 # the latest turn, as a dict
        self.cache_ttl = None            # latest TTL the log revealed
        self.cold_restarts = self.rebuilt_tokens = 0
        self.prompt_context = []         # context size when each recent prompt arrived
        self.recent_outputs = []         # [model, output_tokens] of recent turns
        self.models = {}                 # model -> calls
        self.facts = {}                  # latest live facts from the host tool
        self.updated = None

    # -- updates ---------------------------------------------------------

    def apply(self, events, default_ttl: int, cfg) -> None:
        """Fold neutral events into the totals."""
        for ev in events:
            if isinstance(ev, Turn):
                self._turn(ev, default_ttl, cfg)
            elif isinstance(ev, Prompt):
                self.prompts += 1
                if self.last:
                    keep = cfg.growth_window + 1
                    self.prompt_context = (self.prompt_context + [self.last["context"]])[-keep:]
            elif isinstance(ev, Compaction):
                self.compactions += 1
                self.prompt_context = []     # growth starts over after a compaction

    def _turn(self, t: Turn, default_ttl: int, cfg) -> None:
        if t.cache_ttl:
            self.cache_ttl = t.cache_ttl
        ttl = self.cache_ttl or default_ttl
        ctx = t.context
        gap = (t.ts - self.last["ts"]) if self.last else None
        # A cold restart: the cache expired during a pause and this call had to
        # write most of the context again instead of reading it.
        rebuild = bool(gap is not None and gap > ttl and t.cache_write >= cfg.rebuild_min_tokens
                       and t.cache_write >= cfg.rebuild_share * ctx)
        if rebuild:
            self.cold_restarts += 1
            self.rebuilt_tokens += t.cache_write
        self.calls += 1
        self.input_tokens += t.input_tokens
        self.output_tokens += t.output_tokens
        self.cache_read += t.cache_read
        self.cache_write += t.cache_write
        self.first_ts = self.first_ts or t.ts
        self.last_ts = t.ts
        self.peak_context = max(self.peak_context, ctx)
        self.models[t.model] = self.models.get(t.model, 0) + 1
        self.recent_outputs = (self.recent_outputs + [[t.model, t.output_tokens]])[-cfg.big_model_min_calls:]
        self.last = {"ts": t.ts, "context": ctx, "input": t.input_tokens, "output": t.output_tokens,
                     "cache_read": t.cache_read, "cache_write": t.cache_write, "model": t.model,
                     "gap": gap, "rebuild": rebuild}

    def reset_keep_facts(self) -> SessionState:
        """A fresh state for the same session (log replaced or truncated)."""
        fresh = SessionState(self.source, self.session_id, self.path)
        fresh.facts = self.facts
        return fresh

    # -- (de)serialisation -------------------------------------------------

    def to_dict(self) -> dict:
        d = {k: getattr(self, k) for k in self.FIELDS}
        d["v"] = SCHEMA
        return d

    @classmethod
    def from_dict(cls, d: dict) -> SessionState:
        s = cls(d["source"], d["session_id"], d.get("path"))
        for k in cls.FIELDS:
            if k in d:
                setattr(s, k, d[k])
        return s


class Store:
    """Session records on disk: ``<data_home>/sessions/<source>/<session>.json``."""

    def __init__(self, home: str):
        self.home = home

    def _path(self, source: str, session_id: str) -> str:
        safe = "".join(c for c in session_id if c.isalnum() or c in "-_") or "unknown"
        return os.path.join(self.home, "sessions", _safe(source), safe + ".json")

    def load(self, ref) -> SessionState:
        d = read_json(self._path(ref.source, ref.session_id))
        if isinstance(d, dict) and d.get("v") == SCHEMA and d.get("path") == ref.path:
            return SessionState.from_dict(d)
        state = SessionState(ref.source, ref.session_id, ref.path)
        state.cwd = ref.cwd
        return state

    def save(self, state: SessionState) -> None:
        state.updated = time.time()
        atomic_write(self._path(state.source, state.session_id),
                     json.dumps(state.to_dict(), separators=(",", ":")))

    def all(self):
        """Every stored session, newest activity first."""
        out = []
        root = os.path.join(self.home, "sessions")
        try:
            sources = os.listdir(root)
        except OSError:
            return out
        for src in sources:
            folder = os.path.join(root, src)
            if not os.path.isdir(folder):
                continue
            for name in os.listdir(folder):
                if name.endswith(".json"):
                    d = read_json(os.path.join(folder, name))
                    if isinstance(d, dict) and d.get("v") == SCHEMA and d.get("calls"):
                        out.append(SessionState.from_dict(d))
        out.sort(key=lambda s: s.last_ts or 0, reverse=True)
        return out


def _safe(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in "-_") or "unknown"


def atomic_write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def read_json(path: str):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None
