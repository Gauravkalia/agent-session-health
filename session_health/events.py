"""Neutral records shared by every layer.

Source adapters turn a tool's own log format into these; the core never sees
anything vendor-specific. Plain ``__slots__`` classes rather than dataclasses
keep start-up fast, which matters for a status line that runs on every refresh.
"""

from __future__ import annotations


class Turn:
    """One billed model call, counted once (the adapter removes repeats)."""

    __slots__ = ("ts", "model", "input_tokens", "output_tokens",
                 "cache_read", "cache_write", "cache_ttl")

    def __init__(self, ts: float, model: str, input_tokens: int = 0, output_tokens: int = 0,
                 cache_read: int = 0, cache_write: int = 0, cache_ttl: int | None = None):
        self.ts = ts                        # epoch seconds
        self.model = model
        self.input_tokens = input_tokens    # uncached input
        self.output_tokens = output_tokens
        self.cache_read = cache_read
        self.cache_write = cache_write
        self.cache_ttl = cache_ttl          # seconds, if the log says which cache tier was written

    @property
    def context(self) -> int:
        """Tokens the model saw on this call."""
        return self.input_tokens + self.cache_read + self.cache_write


class Prompt:
    """A message typed by the person (not a tool result or system note)."""

    __slots__ = ("ts",)

    def __init__(self, ts: float | None):
        self.ts = ts


class Compaction:
    """The tool summarised and replaced the conversation history."""

    __slots__ = ("ts",)

    def __init__(self, ts: float | None):
        self.ts = ts


class SessionRef:
    """Where a session lives: which source, its id, its log, its folder."""

    __slots__ = ("source", "session_id", "path", "cwd")

    def __init__(self, source: str, session_id: str, path: str | None, cwd: str | None = None):
        self.source = source
        self.session_id = session_id
        self.path = path
        self.cwd = cwd


class ModelProfile:
    """Facts about the model/tool combination, declared by the source adapter.

    context_window        tokens
    cache_ttl             seconds a prompt-cache entry lives without being read
    autocompact_fraction  share of the window at which the tool compacts (None: never/unknown)
    cache_write_cost      price of a cache write, relative to uncached input (None: unknown)
    cache_read_cost       price of a cache read, relative to uncached input (None: unknown)
    big_model_marker      substring naming the expensive model tier; enables the
                          "big model on small replies" hint (None: hint off)
    """

    __slots__ = ("context_window", "cache_ttl", "autocompact_fraction",
                 "cache_write_cost", "cache_read_cost", "big_model_marker")

    def __init__(self, context_window: int, cache_ttl: int, autocompact_fraction: float | None = None,
                 cache_write_cost: float | None = None, cache_read_cost: float | None = None,
                 big_model_marker: str | None = None):
        self.context_window = context_window
        self.cache_ttl = cache_ttl
        self.autocompact_fraction = autocompact_fraction
        self.cache_write_cost = cache_write_cost
        self.cache_read_cost = cache_read_cost
        self.big_model_marker = big_model_marker


#: Keys a source may put in its "live facts" dict (all optional). Facts come from
#: the host tool at run time (for example a status-line payload), not from logs.
FACT_KEYS = (
    "cost_usd",            # session cost so far, as the tool reports it
    "context_window",      # tokens
    "context_tokens",      # tokens in context right now
    "model_id",
    "model_name",          # display name
    "rate_limit_pct",      # usage of the tool's short rate-limit window, 0-100
    "rate_limit_resets_at",
    "cwd",
    "at",                  # epoch seconds the facts were taken
)
