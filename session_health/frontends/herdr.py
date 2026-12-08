"""herdr frontend: the data feed for the herdr panel mod.

herdr (https://github.com/ogulcancelik/herdr) runs each agent in a terminal and
exports ``HC_TERMINAL_ID`` to it. When a status line runs inside such a terminal,
:func:`remember_terminal` records which session it shows, so the panel can find
the exact log for each agent. Without that record it falls back to the source's
``for_folder`` guess.

The panel (integrations/herdr/session-health/main.js) calls
``session-health herdr --targets '[{"t": "t7", "app": "claude-code", "cwd": "..."}]'``.
"""

from __future__ import annotations

import json
import os
import subprocess
import time

from session_health.events import SessionRef
from session_health.state import atomic_write, read_json

#: herdr's agent ``app`` name -> source adapter name.
APP_TO_SOURCE = {"claude-code": "claude-code", "antigravity": "antigravity"}


def _safe(terminal: str) -> str:
    return "".join(c for c in terminal if c.isalnum())


def remember_terminal(home: str, ref) -> None:
    """Status-line hook: map this herdr terminal to the session it is showing."""
    terminal = _safe(os.environ.get("HC_TERMINAL_ID", ""))
    if not terminal:
        return
    try:
        atomic_write(os.path.join(home, "terminals", terminal + ".json"), json.dumps(
            {"source": ref.source, "session_id": ref.session_id, "path": ref.path,
             "cwd": ref.cwd, "updated": time.time()}))
    except OSError:
        pass


def resolve(home: str, target: dict, get_source):
    """A panel target -> (source, SessionRef, how) or None."""
    source_name = APP_TO_SOURCE.get(target.get("app") or "claude-code")
    if not source_name:
        return None
    source = get_source(source_name)
    terminal = _safe(target.get("t") or "")
    if terminal:
        mapped = read_json(os.path.join(home, "terminals", terminal + ".json"))
        if isinstance(mapped, dict) and mapped.get("path") and mapped.get("source") == source_name:
            ref = SessionRef(source_name, mapped["session_id"], mapped["path"], mapped.get("cwd"))
            return source, ref, "status-line"
    pid = _foreground_pid(terminal) if terminal and hasattr(source, "for_process") else None
    if pid:
        ref = source.for_process(pid, target.get("cwd"))
        if ref:
            return source, ref, "process"
    if target.get("cwd"):
        ref = source.for_folder(target["cwd"])
        if ref:
            return source, ref, "newest-in-folder"
    return None


def _foreground_pid(terminal: str):
    """The pid of the program running in a herdr terminal (``hc get``), or None."""
    try:
        out = subprocess.run(["hc", "get", terminal], capture_output=True, timeout=3, check=False).stdout
        pid = (json.loads(out or b"{}").get("foreground") or {}).get("pid")
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return None
    return pid if isinstance(pid, int) and pid > 0 else None
