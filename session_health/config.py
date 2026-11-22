"""Thresholds and paths. Every number the hints use lives here.

Override any of them in a JSON file at ``$SESSION_HEALTH_CONFIG`` or
``~/.config/session-health/config.json``, for example::

    {"handoff_pct": 0.6, "report_exclude_projects": ["scratch"]}

Unknown keys are ignored; a broken file falls back to the defaults.
"""

import json
import os

DEFAULTS = {
    # Context colour bands (share of the window).
    "context_warn_pct": 0.50,
    "context_high_pct": 0.70,
    # Hint rules.
    "cold_big_context": 50_000,      # cold-cache hint only above this many tokens
    "handoff_pct": 0.70,             # suggest a handoff note and a fresh session
    "few_prompts_left": 5,           # projected prompts before auto-compaction
    "many_compactions": 2,
    "rebuild_min_tokens": 20_000,    # a cold restart re-writes at least this many tokens...
    "rebuild_share": 0.5,            # ...and at least this share of the context
    "big_model_min_calls": 8,        # "big model on small replies": look at the last N calls
    "big_model_small_output": 400,   # ...whose average output is below this
    "low_hit_share": 0.80,
    "low_hit_min_calls": 15,
    "rate_limit_warn_pct": 80,
    "growth_window": 6,              # prompts averaged for context growth
    # Report.
    "report_min_calls": 3,           # skip one-shot helper sessions
    "report_exclude_projects": [],   # folder names to leave out of the report
    # Speed and layout.
    "first_read_max_bytes": 64 * 1024 * 1024,
    "default_width": 120,
}


class Config(dict):
    """The defaults merged with the user's file; read as attributes."""

    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name)


def config_path() -> str:
    return os.environ.get("SESSION_HEALTH_CONFIG") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"),
        "session-health", "config.json")


def load() -> Config:
    cfg = Config(DEFAULTS)
    try:
        with open(config_path(), "r", encoding="utf-8") as f:
            user = json.load(f)
    except (OSError, ValueError):
        return cfg
    if isinstance(user, dict):
        for key, value in user.items():
            if key in DEFAULTS and _same_kind(value, DEFAULTS[key]):
                cfg[key] = value
    return cfg


def _same_kind(value, default) -> bool:
    """Accept a user value only if it has the default's type (ints and floats mix)."""
    number = (int, float)
    if isinstance(default, number) and not isinstance(default, bool):
        return isinstance(value, number) and not isinstance(value, bool)
    return type(value) is type(default)


def data_home() -> str:
    """Where session records live. Never inside a tool's own folder."""
    return os.environ.get("SESSION_HEALTH_HOME") or os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.join(os.path.expanduser("~"), ".local", "share"),
        "session-health")
