"""The source adapter interface.

A source adapter knows one tool's log format and nothing else. It must:

* find sessions (``discover``, and optionally ``for_folder`` / ``from_status``),
* read a log **incrementally** from a byte offset and return neutral events
  (:class:`~session_health.events.Turn`, ``Prompt``, ``Compaction``),
* declare model facts in a :class:`~session_health.events.ModelProfile`.

It must open the tool's files read-only and never write next to them.
See docs/writing-an-adapter.md for a walk-through.
"""

from __future__ import annotations

import os


class ReadResult:
    """What :meth:`Source.read` returns."""

    __slots__ = ("events", "offset", "partial", "restarted", "cwd")

    def __init__(self, events: list, offset: int, partial: bool = False, restarted: bool = False,
                 cwd: str | None = None):
        self.events = events          # neutral events, oldest first
        self.offset = offset          # byte offset to resume from next time
        self.partial = partial        # True if the read skipped the start of the log
        self.restarted = restarted    # True if the log shrank and was re-read from the top
        self.cwd = cwd                # the session's working folder, if the log says


class Source:
    """Base class. Override ``read`` and ``profile``; the rest is optional."""

    #: Registry name, also stored in each session record.
    name = ""
    #: Cache TTL (seconds) to assume until the log reveals the real one.
    default_cache_ttl = 300

    def read(self, ref, offset: int, cursor: dict, first_read_max: int) -> ReadResult:
        """Parse everything appended to ``ref.path`` since ``offset``.

        ``cursor`` is this adapter's private dict, saved with the session record
        between runs (for example recent de-duplication keys). Mutate it in place.
        """
        raise NotImplementedError

    def profile(self, model_id: str | None, facts: dict, state) -> object:
        """Return the :class:`ModelProfile` for this session's model."""
        raise NotImplementedError

    def discover(self, root: str | None = None, since: float = 0.0) -> list:
        """SessionRefs for logs modified after ``since`` (used by ``backfill``)."""
        return []

    def for_folder(self, cwd: str):
        """Best guess at the live session running in folder ``cwd``, or None."""
        return None

    def from_status(self, payload: dict):
        """(SessionRef, live facts) from a status-line payload the host tool pipes in.

        Only tools with a status-line hook implement this.
        """
        raise NotImplementedError("%s has no status-line payload" % self.name)


def read_appended_lines(path: str, offset: int, first_read_max: int):
    """Complete lines appended to ``path`` since ``offset``.

    Returns ``(lines, new_offset, partial, restarted)``. A half-written last line
    is left for the next call. If the file shrank (replaced or truncated) it is
    re-read from the top and ``restarted`` is True, so the caller can reset its
    totals. On a first read of a file larger than ``first_read_max`` only the
    tail is read and ``partial`` is True. The file is opened read-only.
    """
    size = os.path.getsize(path)
    restarted = size < offset
    if restarted:
        offset = 0
    start, partial = offset, False
    if start == 0 and size > first_read_max:
        start, partial = size - first_read_max, True
    if start >= size:
        return [], offset, False, restarted
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read(size - start)
    end = data.rfind(b"\n")
    if end < 0:
        return [], offset, False, restarted
    lines = data[:end + 1].split(b"\n")
    if partial:
        lines = lines[1:]               # the first line of a tail read is cut
    return [ln.decode("utf-8", "replace") for ln in lines if ln], start + end + 1, partial, restarted
