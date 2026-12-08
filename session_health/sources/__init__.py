"""Source adapter registry. Adapters are imported only when used."""

from __future__ import annotations

import importlib

#: name -> "module:Class". Add a line here to register a new adapter.
REGISTRY = {
    "claude-code": "session_health.sources.claude_code:ClaudeCodeSource",
    "antigravity": "session_health.sources.antigravity:AntigravitySource",
}

DEFAULT_SOURCE = "claude-code"


def get_source(name: str | None = None):
    name = name or DEFAULT_SOURCE
    try:
        target = REGISTRY[name]
    except KeyError:
        raise SystemExit("unknown source %r (known: %s)" % (name, ", ".join(sorted(REGISTRY))))
    module, _, cls = target.partition(":")
    return getattr(importlib.import_module(module), cls)()
