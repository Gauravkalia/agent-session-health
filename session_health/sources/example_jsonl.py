"""EXAMPLE ADAPTER: a template, not support for any real tool.

This reads an *invented* JSONL format so the adapter interface can be shown and
tested end to end without depending on a specific vendor. It is deliberately not
in the registry. Copy it when writing an adapter for a real tool, replace
``_parse`` with that tool's format, and add fixtures taken from that tool.

The invented format, one object per line::

    {"kind": "prompt", "ts": "2026-01-01T10:00:00Z"}
    {"kind": "turn", "ts": "...", "id": "r1", "model": "acme-large",
     "in": 120, "out": 300, "cache_read": 9000, "cache_write": 400}
    {"kind": "compaction", "ts": "..."}
"""

from __future__ import annotations

import json

from session_health.events import Compaction, ModelProfile, Prompt, Turn
from session_health.fmt import parse_iso
from session_health.sources.base import ReadResult, Source, read_appended_lines


class ExampleJsonlSource(Source):
    name = "example-jsonl"
    default_cache_ttl = 300

    def read(self, ref, offset, cursor, first_read_max):
        try:
            lines, new_offset, partial, restarted = read_appended_lines(ref.path, offset, first_read_max)
        except OSError:
            return ReadResult([], offset)
        if restarted:
            cursor.clear()
        seen = cursor.setdefault("ids", [])
        events = [ev for ev in (self._parse(line, seen) for line in lines) if ev is not None]
        del seen[:-256]
        return ReadResult(events, new_offset, partial, restarted)

    @staticmethod
    def _parse(line, seen):
        try:
            e = json.loads(line)
        except ValueError:
            return None
        ts = parse_iso(e.get("ts"))
        kind = e.get("kind")
        if kind == "prompt":
            return Prompt(ts)
        if kind == "compaction":
            return Compaction(ts)
        if kind == "turn" and ts is not None and e.get("id") not in seen:
            seen.append(e.get("id"))
            return Turn(ts, e.get("model", "unknown"), e.get("in", 0), e.get("out", 0),
                        e.get("cache_read", 0), e.get("cache_write", 0))
        return None

    def profile(self, model_id, facts, state):
        # Declare what you know about the tool's models. Leave a field None when
        # unknown: the core then skips the hints that need it.
        return ModelProfile(context_window=128_000, cache_ttl=self.default_cache_ttl,
                            autocompact_fraction=None)
