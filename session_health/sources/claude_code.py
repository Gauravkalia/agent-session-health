"""Claude Code source adapter (the reference adapter).

Reads the JSONL session logs Claude Code keeps under ``~/.claude/projects``::

    <root>/<project-folder>/<session-id>.jsonl
    <root>/<project-folder>/<session-id>/subagents/*.jsonl   (not read: subagent
        context is separate from the main conversation's)

Format rules used here (Claude Code 2.1.x):

* Usage is on ``type == "assistant"`` lines under ``message.usage``:
  ``input_tokens``, ``output_tokens``, ``cache_read_input_tokens``,
  ``cache_creation_input_tokens``, plus ``cache_creation.ephemeral_5m_input_tokens``
  / ``ephemeral_1h_input_tokens`` saying which cache tier was written.
* A reply with several content blocks is logged once per block with the same
  usage: de-duplicate on ``message.id`` + ``requestId`` (else ``uuid``).
* ``message.model == "<synthetic>"`` is written by Claude Code itself, not billed.
* Sidechain (subagent) lines are skipped.
* A compaction writes ``type == "system"``, ``subtype == "compact_boundary"``.
* A person's message is a ``type == "user"`` line with ``origin.kind == "human"``
  (older logs: plain text content that isn't a tool result or ``<command>`` note).

The status-line payload (piped on stdin) gives ``session_id``, ``transcript_path``,
``model``, ``workspace``, ``cost.total_cost_usd``, ``context_window.*`` and
``rate_limits.five_hour``.

Files under ~/.claude are opened read-only.
"""

from __future__ import annotations

import json
import os
import time

from session_health.events import Compaction, ModelProfile, Prompt, SessionRef, Turn
from session_health.fmt import parse_iso
from session_health.sources.base import ReadResult, Source, read_appended_lines

SYNTHETIC_MODEL = "<synthetic>"
STANDARD_WINDOW = 200_000
LARGE_WINDOW = 1_000_000
TTL_5M, TTL_1H = 300, 3600

#: ASSUMPTION: share of the window at which Claude Code auto-compacts. The real
#: value comes from an internal per-model table; CLAUDE_AUTOCOMPACT_PCT_OVERRIDE
#: (a percentage) is honoured when set.
AUTOCOMPACT_FRACTION = 0.835

#: Anthropic's published prompt-caching prices, relative to uncached input.
CACHE_READ_COST = 0.1
CACHE_WRITE_COST = {TTL_5M: 1.25, TTL_1H: 2.0}

#: Model names containing this are the expensive tier ("big model" hint).
BIG_MODEL_MARKER = "opus"

RECENT_KEYS = 256   # repeats of a reply are adjacent; this is plenty


def projects_root() -> str:
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "projects")


def folder_name(cwd: str) -> str:
    """Claude Code's project folder name for a working directory."""
    return "".join(c if c.isalnum() else "-" for c in cwd)


class ClaudeCodeSource(Source):
    name = "claude-code"
    default_cache_ttl = TTL_5M      # the API default; logs reveal 1h when used

    # -- finding sessions ------------------------------------------------

    def from_status(self, payload: dict):
        ws = payload.get("workspace") or {}
        cwd = ws.get("current_dir") or payload.get("cwd")
        ref = SessionRef(self.name, payload.get("session_id") or "unknown",
                         payload.get("transcript_path"), cwd)
        cw = payload.get("context_window") or {}
        model = payload.get("model") or {}
        five = (payload.get("rate_limits") or {}).get("five_hour") or {}
        has_usage = isinstance(cw.get("current_usage"), dict)
        facts = {
            "at": time.time(),
            "cost_usd": (payload.get("cost") or {}).get("total_cost_usd"),
            "context_window": cw.get("context_window_size"),
            "context_tokens": cw.get("total_input_tokens") if has_usage else None,
            "model_id": model.get("id"),
            "model_name": model.get("display_name"),
            "rate_limit_pct": five.get("used_percentage"),
            "rate_limit_resets_at": five.get("resets_at"),
            "cwd": cwd,
        }
        return ref, facts

    def for_folder(self, cwd: str):
        folder = os.path.join(projects_root(), folder_name(cwd))
        best = None
        try:
            for name in os.listdir(folder):
                if name.endswith(".jsonl"):
                    path = os.path.join(folder, name)
                    mtime = os.path.getmtime(path)
                    if best is None or mtime > best[0]:
                        best = (mtime, path)
        except OSError:
            return None
        if not best:
            return None
        return SessionRef(self.name, os.path.basename(best[1])[:-6], best[1], cwd)

    def discover(self, root: str | None = None, since: float = 0.0) -> list:
        root = root or projects_root()
        refs = []
        try:
            projects = sorted(os.listdir(root))
        except OSError:
            return refs
        for proj in projects:
            folder = os.path.join(root, proj)
            if not os.path.isdir(folder):
                continue
            for name in sorted(os.listdir(folder)):
                path = os.path.join(folder, name)
                if name.endswith(".jsonl") and os.path.getmtime(path) >= since:
                    refs.append(SessionRef(self.name, name[:-6], path))
        return refs

    # -- reading ---------------------------------------------------------

    def read(self, ref, offset: int, cursor: dict, first_read_max: int) -> ReadResult:
        if not ref.path:
            return ReadResult([], offset)
        try:
            lines, new_offset, partial, restarted = read_appended_lines(ref.path, offset, first_read_max)
        except OSError:
            return ReadResult([], offset)
        if restarted:
            cursor.clear()
        keys = cursor.setdefault("keys", [])
        events = []
        for line in lines:
            ev = self._parse(line, keys, cursor)
            if ev is not None:
                events.append(ev)
        del keys[:-RECENT_KEYS]
        return ReadResult(events, new_offset, partial, restarted, cursor.get("cwd"))

    def _parse(self, line: str, keys: list, cursor: dict):
        # Cheap substring checks first: most bytes are tool output we never need.
        if '"assistant"' in line and '"usage"' in line:
            entry = _loads(line)
            if entry and entry.get("type") == "assistant":
                if "cwd" not in cursor and isinstance(entry.get("cwd"), str):
                    cursor["cwd"] = entry["cwd"]
                return _turn(entry, keys)
        elif '"compact_boundary"' in line:
            entry = _loads(line)
            if entry and entry.get("subtype") == "compact_boundary":
                return Compaction(parse_iso(entry.get("timestamp")))
        elif '"user"' in line:
            if '"tool_result"' in line and '"human"' not in line:
                return None
            entry = _loads(line)
            if entry and entry.get("type") == "user" and _is_human(entry):
                return Prompt(parse_iso(entry.get("timestamp")))
        return None

    # -- model facts -----------------------------------------------------

    def profile(self, model_id: str | None, facts: dict, state) -> ModelProfile:
        window = facts.get("context_window")
        if not (isinstance(window, int) and window > 0):
            mid = (model_id or "").lower()
            large = "[1m]" in mid or "-1m" in mid or state.peak_context > STANDARD_WINDOW
            window = LARGE_WINDOW if large else STANDARD_WINDOW
        ttl = state.cache_ttl or self.default_cache_ttl
        return ModelProfile(
            context_window=window,
            cache_ttl=ttl,
            autocompact_fraction=_autocompact_fraction(),
            cache_write_cost=CACHE_WRITE_COST.get(ttl),
            cache_read_cost=CACHE_READ_COST,
            big_model_marker=BIG_MODEL_MARKER,
        )


# -- helpers ------------------------------------------------------------------

def _loads(line: str):
    try:
        entry = json.loads(line)
    except ValueError:
        return None
    return entry if isinstance(entry, dict) else None


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _turn(entry: dict, keys: list):
    msg = entry.get("message")
    if not isinstance(msg, dict) or entry.get("isSidechain"):
        return None
    usage = msg.get("usage")
    model = msg.get("model") if isinstance(msg.get("model"), str) else "unknown"
    if not isinstance(usage, dict) or model == SYNTHETIC_MODEL:
        return None
    mid, rid = msg.get("id"), entry.get("requestId")
    key = ("%s:%s" % (mid, rid)) if mid and rid else "uuid:%s" % entry.get("uuid")
    if key in keys:
        return None
    keys.append(key)
    ts = parse_iso(entry.get("timestamp"))
    if ts is None:
        return None
    ttl = None
    tiers = usage.get("cache_creation")
    if isinstance(tiers, dict):
        if _count(tiers.get("ephemeral_1h_input_tokens")):
            ttl = TTL_1H
        elif _count(tiers.get("ephemeral_5m_input_tokens")):
            ttl = TTL_5M
    return Turn(ts, model,
                input_tokens=_count(usage.get("input_tokens")),
                output_tokens=_count(usage.get("output_tokens")),
                cache_read=_count(usage.get("cache_read_input_tokens")),
                cache_write=_count(usage.get("cache_creation_input_tokens")),
                cache_ttl=ttl)


def _is_human(entry: dict) -> bool:
    if entry.get("isMeta") or entry.get("isCompactSummary") or entry.get("isSidechain"):
        return False
    origin = entry.get("origin")
    if isinstance(origin, dict):
        return origin.get("kind") == "human"
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return not content.lstrip().startswith("<")
    if isinstance(content, list):
        kinds = {b.get("type") for b in content if isinstance(b, dict)}
        if "tool_result" in kinds:
            return False
        texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        return bool(texts) and not texts[0].lstrip().startswith("<")
    return False


def _autocompact_fraction() -> float:
    raw = os.environ.get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE")
    try:
        value = float(raw) / 100.0 if raw else None
    except ValueError:
        value = None
    return value if value and 0 < value <= 1 else AUTOCOMPACT_FRACTION
