# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Antigravity CLI (`agy`) source adapter: reads its per-conversation SQLite
  databases read-only (immutable when Antigravity isn't running), with typed
  prompts, model replies (uncached and cached input, output) and compactions.
  Context window 1,048,576; cost, cache writes and auto-compaction point are
  left unknown because Antigravity doesn't record them.
- The herdr panel shows Antigravity panes. `agy` reports no `app` to herdr, so
  the panel also knows agents by herdr's program key. Each pane is matched to
  its own conversation through its process: the `agy` log that names the pane's
  pid, and the last conversation that log mentions (newest in the folder when
  that fails).

## [0.1.0] - 2026-11-23

First public release.

### Added
- Layered design: source adapters → vendor-neutral core → frontends.
- Claude Code source adapter: incremental JSONL reader (de-duplication,
  compaction markers, human prompts, 5-minute/1-hour cache tiers), status-line
  payload mapping, and model profile (context window, cache TTL, cache pricing).
- Core metrics: warm/cold prompt cache with time left, context use and growth,
  prompts to auto-compaction, cold restarts, cache-hit share, cost and burn rate.
- Hints in priority order, with thresholds configurable in a JSON file.
- Frontends: terminal status line (fits narrow panes), `detail --json`, a herdr
  panel, and a habits `report` across sessions.
- `backfill` to build history from past logs, `demo` with synthetic sessions.
- Example adapter for an invented log format, and an adapter-writing guide.
- Offline test suite on synthetic fixtures; CI on Python 3.9–3.13.
