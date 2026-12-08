# agent-session-health

**See at a glance whether your AI coding session is warm, how full its context is, and what it's costing, before your next message pays to rebuild the cache.**

[![tests](https://github.com/Gauravkalia/agent-session-health/actions/workflows/tests.yml/badge.svg)](https://github.com/Gauravkalia/agent-session-health/actions/workflows/tests.yml)
![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-3776AB?logo=python&logoColor=white)
![No dependencies](https://img.shields.io/badge/dependencies-none-brightgreen)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

<p align="center">
  <img src="docs/images/statusline.svg" alt="Status line examples: a cold cache with a re-write warning, a warm mid-task session, and a nearly full context" width="880">
</p>

## Why

Coding agents lean on **prompt caching**. While the cache is warm, each turn re-reads the conversation at about a tenth of the normal input price. The cache expires after a short TTL (5 minutes or 1 hour, depending on the setup). Come back after lunch and your next message **re-writes the whole context** into cache. With Anthropic's published prices, a 1-hour cache write costs about **20× a cached read** for the same tokens. On a 200k-token session that is one expensive "hi, where were we?".

You can't see any of this from the prompt. session-health shows it:

- **Warm or cold**, with the time left before the cache expires.
- **Context used**, how fast it grows per prompt, and how many prompts remain before auto-compaction.
- **Cost and burn rate**, cache-hit share, cold restarts and compactions so far.
- **One hint** when something needs action: *"cold cache: next msg re-writes 207k; /compact or /clear first if changing task"*.
- A **`report`** of your recent sessions that shows the habits worth changing.

It runs as a terminal **status line** (about 50 ms per refresh, standard library only), as a **panel in [herdr](https://github.com/ogulcancelik/herdr)**, or as **JSON** for any other UI.

<p align="center">
  <img src="docs/images/herdr-panel.png" alt="herdr panel showing a cold session in detail and two other sessions (synthetic demo data)" width="420">
</p>

## Quick start

Requirements: Python 3.9+ and macOS or Linux. There are no dependencies.

```sh
git clone https://github.com/Gauravkalia/agent-session-health.git
cd agent-session-health
./install.sh        # Claude Code status line + herdr panel (if herdr is installed)
```

`install.sh` backs up `~/.claude/settings.json`, adds a `statusLine` entry, prints the diff, and copies the herdr panel if herdr is installed. Running Claude Code sessions pick it up within seconds. To undo: `./uninstall.sh` (add `--purge` to delete stored session records too).

Try it without installing anything:

```sh
./session-health demo                                   # synthetic sessions
./session-health detail --transcript path/to/session.jsonl
./session-health backfill --days 30 && ./session-health report
```

Or install it as a command: `pip install .` gives you `session-health`.

## What the status line shows

```
○ cold 1h35m │ ctx 207k/1M 21% │ +21k/prompt ~29 left │ $7.40 $2.95/h │ hit 99% │ 1 cold │ 9p 2h30m │ 5h 12%
↳ cold cache: next msg re-writes 207k (~20× a cached read); /compact or /clear first if changing task
```

| Field | Meaning |
|---|---|
| `● warm 51m` / `○ cold 1h35m` | The cache is alive (time left before it expires) or has expired (time idle). Measured as time since the last reply against the cache TTL. |
| `ctx 207k/1M 21%` | Tokens in context on the last turn (input + cache read + cache write) out of the model's window. Green below 50%, yellow below 70%, red above. |
| `+21k/prompt ~29 left` | Average context growth per prompt, and the projected prompts left before auto-compaction. |
| `$7.40 $2.95/h` | Session cost as the agent reports it, and the burn rate. |
| `hit 99%` | Share of input tokens served from cache. |
| `1 cold`, `2× compact` | Cold restarts (a pause past the TTL followed by a large re-write) and compactions. |
| `9p 2h30m` | Prompts typed and session age. |
| `5h 12%` | Rate-limit usage, when the agent reports it. |
| `↳ …` | The most urgent hint. The herdr panel and `detail` list all of them. |

On narrow panes the least important fields drop first. Cache state and context always stay.

## Architecture

```mermaid
flowchart LR
  subgraph Sources["Source adapters (one per tool)"]
    CC["Claude Code<br/>JSONL logs + status payload"]
    EX["your adapter<br/>(see the guide)"]
  end
  subgraph Core["Core (vendor-neutral)"]
    EV["events<br/>Turn · Prompt · Compaction"]
    ST["state<br/>incremental totals"]
    ME["metrics + hints"]
    EV --> ST --> ME
  end
  subgraph Frontends
    SL["status line"]
    JS["detail --json"]
    HP["herdr panel"]
    RP["report"]
  end
  CC -- "events + ModelProfile" --> EV
  EX -.-> EV
  ME --> SL & JS & HP & RP
```

- **Sources** (`session_health/sources/`) find sessions, read logs **incrementally** from a stored byte offset, and emit neutral events. They also declare a `ModelProfile`: context window, cache TTL, auto-compaction point, cache pricing, and which vendor-only hints apply.
- **Core** (`events`, `state`, `metrics`, `pipeline`) folds events into totals and computes metrics and hints. A test fails if any vendor or frontend name appears here.
- **Frontends** (`session_health/frontends/`, `integrations/herdr/`) render the same metrics dict. Anything that can run a command can use `session-health detail --json`.

Each refresh parses only the lines appended since the last one, so a 50 MB log costs about the same as a new one. Records live in `~/.local/share/session-health/`. Tools' files are only ever read.

## Supported integrations

| Integration | Kind | Status |
|---|---|---|
| ![Claude Code](https://img.shields.io/badge/Claude%20Code-source%20%2B%20status%20line-D97757?logo=claude&logoColor=white) | Source adapter, status line | Supported (reference adapter, tested against Claude Code 2.1.x log format) |
| ![herdr](https://img.shields.io/badge/herdr-panel-555) <!-- herdr logo placeholder: add herdr's official logo only with written permission from its maintainers --> | Frontend panel | Supported (herdr desktop app 0.1.x mod API) |
| Any UI | `detail --json` | Stable fields, versioned by `metrics_version` |
| Antigravity CLI (`agy`) | Source adapter, herdr panel | Supported: context, growth, cache-hit share, compactions. No status line (Antigravity has no status-line hook) and no cost (not recorded). Each herdr pane is matched to its own conversation through its `agy` process. Try `session-health detail --source antigravity`. |
| Other agents (Codex, Gemini CLI, opencode, …) | Source adapter | **Not yet.** Their log formats differ. See [writing an adapter](docs/writing-an-adapter.md). |

*Claude and Claude Code are trademarks of Anthropic, PBC. herdr is a separate open-source project. This project is independent and is not affiliated with or endorsed by Anthropic or herdr.*

## Configuration

Every threshold has a default in [`session_health/config.py`](session_health/config.py). Override any of them in `~/.config/session-health/config.json` (or `$SESSION_HEALTH_CONFIG`):

```json
{ "handoff_pct": 0.6, "cold_big_context": 80000, "report_exclude_projects": ["scratch"] }
```

| Setting | Default | Effect |
|---|---|---|
| `context_warn_pct` / `context_high_pct` | 0.50 / 0.70 | Context colour bands |
| `cold_big_context` | 50,000 | Cold-cache hint only above this many tokens |
| `handoff_pct` | 0.70 | "Write a handoff note and start fresh" |
| `few_prompts_left` | 5 | "Compact now at a clean point" |
| `many_compactions` | 2 | "Start fresh with a handoff note" |
| `rebuild_min_tokens` / `rebuild_share` | 20,000 / 0.5 | What counts as a cold restart |
| `big_model_min_calls` / `big_model_small_output` | 8 / 400 | "Big model on small replies" (only for sources that name a big tier) |
| `low_hit_share` / `low_hit_min_calls` | 0.80 / 15 | Low cache-hit warning |
| `rate_limit_warn_pct` | 80 | Rate-limit warning |
| `report_min_calls` | 3 | `report` skips one-shot helper sessions |
| `report_exclude_projects` | `[]` | Folder names to leave out of `report` (for example background agents) |

Environment: `SESSION_HEALTH_HOME` (data folder), `NO_COLOR`, `SESSION_HEALTH_WIDTH`, `SESSION_HEALTH_DEBUG=1` (show errors on stderr). For Claude Code, `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` is honoured.

### Model facts: verified vs assumed (Claude Code adapter)

| Fact | Source |
|---|---|
| Cache TTL | **Read from each turn's log** (`cache_creation.ephemeral_1h_input_tokens` / `ephemeral_5m_input_tokens`). Defaults to 5 minutes until a turn shows it. |
| Context window | **From the status-line payload** (`context_window.context_window_size`). Otherwise inferred: 1M for `[1m]` model ids or any turn above 200k, else 200k. |
| Cache pricing | Anthropic's published multipliers: read 0.1×, 5-minute write 1.25×, 1-hour write 2× uncached input. |
| Auto-compaction point | **Assumption: 83.5% of the window.** Claude Code uses an internal per-model table. Set `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE` to match yours. |

## Adding an adapter

The [adapter guide](docs/writing-an-adapter.md) walks through the interface (`read`, `profile`, plus optional `discover`, `for_folder` and `from_status`). [`example_jsonl.py`](session_health/sources/example_jsonl.py) is a complete, tested template for an invented format. Only adapters checked against a tool's real logs go into the registry.

## Development

```sh
python3 -m unittest discover -s tests -t . -v   # offline, synthetic fixtures only
python3 scripts/render_statusline_svg.py        # regenerate the README image
```

CI runs the suite on Python 3.9–3.13 on Linux and macOS. See [CONTRIBUTING.md](CONTRIBUTING.md) and [CHANGELOG.md](CHANGELOG.md).

## License

[MIT](LICENSE)
