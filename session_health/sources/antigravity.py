"""Antigravity CLI source adapter (Google's ``agy``).

Antigravity keeps one SQLite database per conversation::

    ~/.gemini/antigravity-cli/conversations/<conversation-id>.db

The databases are in WAL mode and are opened read-only. When Antigravity is not
running there is no ``-shm`` file, a plain read-only open fails, and the file is
opened ``immutable`` instead (everything is then in the main file anyway).

Format rules used here (read from Antigravity CLI logs, December 2026; Google
does not document them, so they are checked by tests, not assumed elsewhere):

* Table ``steps`` holds the conversation in order (``idx``). ``step_type`` says
  what a step is: ``14`` a message the person typed, ``15`` a model reply,
  ``23`` a compaction (the context drops to a summary right after it); other
  types are tool calls and system notes.
* ``steps.metadata`` is a protobuf message. Field 1 is a ``Timestamp`` (when the
  step started), field 8 one for when it finished, field 9 the usage of a model
  reply: ``9.1`` model number, ``9.2`` uncached input tokens, ``9.3`` output
  tokens, ``9.5`` cached input tokens. ``9.2 + 9.5`` is the context the model saw.
* Table ``trajectory_metadata_blob`` holds the workspace as a ``file://`` URI in
  field ``1.1``.
* Conversations with no typed message are Antigravity's own helper calls.

Antigravity doesn't report cost, cache writes or its cache TTL, so the profile
leaves those unknown and the core skips the hints that need them.
"""

from __future__ import annotations

import os
import sqlite3
from urllib.parse import unquote, urlparse

from session_health.events import Compaction, ModelProfile, Prompt, SessionRef, Turn
from session_health.sources.base import ReadResult, Source

PROMPT, REPLY, COMPACTION = 14, 15, 23

#: Gemini models' input window (Antigravity's own config says 1,048,576; its
#: sessions run well past 262k before compacting).
CONTEXT_WINDOW = 1_048_576

#: ASSUMPTION: Gemini's implicit cache TTL isn't published. Used only for warm/cold.
DEFAULT_TTL = 300


def conversations_root() -> str:
    return os.environ.get("SESSION_HEALTH_ANTIGRAVITY_DIR") or os.path.join(
        os.path.expanduser("~"), ".gemini", "antigravity-cli", "conversations")


class AntigravitySource(Source):
    name = "antigravity"
    default_cache_ttl = DEFAULT_TTL

    # -- finding sessions ------------------------------------------------

    def discover(self, root: str | None = None, since: float = 0.0) -> list:
        refs = []
        for path in _databases(root or conversations_root()):
            if _mtime(path) >= since:
                refs.append(SessionRef(self.name, _session_id(path), path))
        return refs

    def for_folder(self, cwd: str):
        want = os.path.realpath(cwd)
        paths = sorted(_databases(conversations_root()), key=_mtime, reverse=True)
        for path in paths:
            try:
                with _open(path) as db:
                    if _workspace(db) == want and _has_prompt(db):
                        return SessionRef(self.name, _session_id(path), path, cwd)
            except sqlite3.Error:
                continue
        return None

    # -- reading ---------------------------------------------------------

    def read(self, ref, offset: int, cursor: dict, first_read_max: int) -> ReadResult:
        """``offset`` is the next step ``idx`` to read, not a byte offset."""
        if not ref.path:
            return ReadResult([], offset)
        try:
            with _open(ref.path) as db:
                last = db.execute("SELECT MAX(idx) FROM steps").fetchone()[0]
                restarted = last is not None and last + 1 < offset
                if restarted:
                    cursor.clear()
                    offset = 0
                if "cwd" not in cursor:
                    cwd = _workspace(db)
                    if cwd:
                        cursor["cwd"] = cwd
                rows = db.execute("SELECT idx, step_type, metadata FROM steps WHERE idx >= ? ORDER BY idx",
                                  (offset,)).fetchall()
        except sqlite3.Error:
            return ReadResult([], offset)
        events = []
        for n, (idx, step_type, metadata) in enumerate(rows):
            ev = _event(step_type, metadata)
            if ev is _PENDING:
                if n == len(rows) - 1:
                    break                # the reply still being written: read it next time
                continue                 # steps came after it, so it never got usage
            if ev is not None:
                events.append(ev)
            offset = idx + 1
        return ReadResult(events, offset, False, restarted, cursor.get("cwd"))

    # -- model facts -----------------------------------------------------

    def profile(self, model_id: str | None, facts: dict, state) -> ModelProfile:
        return ModelProfile(context_window=CONTEXT_WINDOW,
                            cache_ttl=state.cache_ttl or self.default_cache_ttl,
                            autocompact_fraction=None, cache_write_cost=None,
                            cache_read_cost=None, big_model_marker=None)


# -- SQLite -------------------------------------------------------------------

def _open(path: str):
    """Read-only; ``immutable`` when Antigravity isn't running (no -shm to share)."""
    uri = "file:%s?mode=ro" % path.replace("?", "%3f").replace("#", "%23")
    try:
        db = sqlite3.connect(uri, uri=True)
        db.execute("SELECT 1 FROM steps LIMIT 1").fetchone()
        return db
    except sqlite3.OperationalError:
        return sqlite3.connect(uri + "&immutable=1", uri=True)


def _databases(root: str) -> list:
    try:
        return [os.path.join(root, n) for n in sorted(os.listdir(root)) if n.endswith(".db")]
    except OSError:
        return []


def _mtime(path: str) -> float:
    """A live session writes to the -wal file first."""
    best = 0.0
    for p in (path, path + "-wal"):
        try:
            best = max(best, os.path.getmtime(p))
        except OSError:
            pass
    return best


def _session_id(path: str) -> str:
    return os.path.basename(path)[:-3]


def _has_prompt(db) -> bool:
    return db.execute("SELECT 1 FROM steps WHERE step_type = ? LIMIT 1", (PROMPT,)).fetchone() is not None


def _workspace(db):
    row = db.execute("SELECT data FROM trajectory_metadata_blob LIMIT 1").fetchone()
    uri = _first(_field(_fields(row[0] if row else b""), 1), 1)
    if not isinstance(uri, bytes) or not uri.startswith(b"file://"):
        return None
    return os.path.realpath(unquote(urlparse(uri.decode("utf-8", "replace")).path))


# -- steps -> events ----------------------------------------------------------

_PENDING = object()


def _event(step_type: int, metadata):
    if step_type not in (PROMPT, REPLY, COMPACTION):
        return None
    meta = _fields(metadata or b"")
    started = _timestamp(_first(meta, 1))
    if step_type == PROMPT:
        return Prompt(started)
    if step_type == COMPACTION:
        return Compaction(started)
    usage = _fields(_first(meta, 9) or b"")
    if not usage:
        return _PENDING
    ts = _timestamp(_first(meta, 8)) or started
    if ts is None:
        return None
    model = _first(usage, 1)
    return Turn(ts, "gemini#%s" % model if isinstance(model, int) else "gemini",
                input_tokens=_count(_first(usage, 2)), output_tokens=_count(_first(usage, 3)),
                cache_read=_count(_first(usage, 5)), cache_write=0)


def _timestamp(raw):
    seconds = _first(_fields(raw), 1) if isinstance(raw, bytes) else None
    return float(seconds) if isinstance(seconds, int) and seconds > 0 else None


def _count(value) -> int:
    return value if isinstance(value, int) and value >= 0 else 0


# -- a minimal protobuf reader (top level of one message; nest by calling again) ------

def _varint(b: bytes, i: int):
    result = shift = 0
    while True:
        c = b[i]
        i += 1
        result |= (c & 0x7F) << shift
        shift += 7
        if c < 0x80:
            return result, i


def _fields(b) -> dict:
    """field number -> list of values (ints for varints, bytes for length-delimited).

    Returns what it could read before any malformed byte: never raises.
    """
    out = {}
    if not isinstance(b, (bytes, bytearray)):
        return out
    i = 0
    try:
        while i < len(b):
            key, i = _varint(b, i)
            num, wire = key >> 3, key & 7
            if wire == 0:
                value, i = _varint(b, i)
            elif wire == 2:
                n, i = _varint(b, i)
                if i + n > len(b):
                    break
                value, i = bytes(b[i:i + n]), i + n
            elif wire == 1:
                value, i = None, i + 8
            elif wire == 5:
                value, i = None, i + 4
            else:
                break
            out.setdefault(num, []).append(value)
    except IndexError:
        pass
    return out


def _first(fields: dict, num: int):
    values = fields.get(num)
    return values[0] if values else None


def _field(fields: dict, num: int) -> dict:
    return _fields(_first(fields, num))
