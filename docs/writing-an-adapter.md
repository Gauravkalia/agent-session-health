# Writing a source adapter

A source adapter teaches session-health one tool's log format. The core and the
frontends never change: once your adapter emits neutral events, the status line,
`detail --json`, the herdr panel and `report` all work.

A complete, tested template is in
[`session_health/sources/example_jsonl.py`](../session_health/sources/example_jsonl.py).
It reads an **invented** format, so copy it rather than register it.

## 1. Look at the real logs first

Find where the tool keeps sessions and how it writes them: JSONL, SQLite, or one
file per message. Note:

- how a billed model call is recorded, and whether it can appear more than once
  (streaming updates, retries, one line per content block);
- the token fields: uncached input, output, cache read, cache write;
- how a person's message differs from tool output or system notes;
- whether compaction or summarisation leaves a marker;
- the cache TTL and pricing the provider documents.

Don't guess. If a field isn't in the logs, leave it out. The core skips the
hints that would need it.

## 2. Implement the interface

```python
from session_health.events import Compaction, ModelProfile, Prompt, SessionRef, Turn
from session_health.sources.base import ReadResult, Source, read_appended_lines

class MyToolSource(Source):
    name = "my-tool"            # registry key, stored in each session record
    default_cache_ttl = 300     # until the log reveals the real TTL

    def read(self, ref, offset, cursor, first_read_max):
        lines, new_offset, partial, restarted = read_appended_lines(ref.path, offset, first_read_max)
        if restarted:
            cursor.clear()      # the log was replaced: forget de-dup state
        events = [...]          # Turn / Prompt / Compaction, oldest first
        return ReadResult(events, new_offset, partial, restarted, cwd=None)

    def profile(self, model_id, facts, state):
        return ModelProfile(context_window=..., cache_ttl=state.cache_ttl or self.default_cache_ttl,
                            autocompact_fraction=None, cache_write_cost=None, cache_read_cost=None,
                            big_model_marker=None)
```

| Method | Required | Purpose |
|---|---|---|
| `read(ref, offset, cursor, first_read_max)` | yes | Parse what was appended since `offset`. `cursor` is your private dict, saved between runs. |
| `profile(model_id, facts, state)` | yes | Model facts. Use `None` for anything you can't back up. |
| `discover(root, since)` | for `backfill` | Every session log modified after `since`. |
| `for_folder(cwd)` | for the herdr panel | Best guess at the live session in a folder. |
| `from_status(payload)` | for a status line | Map the tool's status-line payload to `(SessionRef, facts)`. |

Rules:

- **Read only.** Never write next to the tool's files.
- **Incremental.** Return the new byte offset; leave a half-written last line for
  the next call (`read_appended_lines` does this for line-based logs).
- **Count each model call once.** Keep recent de-dup keys in `cursor`, bounded.
- **Neutral events only.** Anything vendor-specific stays in your module.
- A vendor-only hint is switched on through the profile: for example,
  `big_model_marker="opus"` enables "big model on small replies".

## 3. Register it

Add one line to `REGISTRY` in `session_health/sources/__init__.py`:

```python
"my-tool": "session_health.sources.my_tool:MyToolSource",
```

Then `session-health detail --source my-tool --transcript PATH` works. For the
herdr panel, map herdr's agent `app` name to your source in `APP_TO_SOURCE`
(`session_health/frontends/herdr.py`) and add it to `SUPPORTED_APPS` in the mod.

## 4. Test it

Put fixtures under `tests/fixtures/<your-source>/`. They should follow the tool's
**real structure** with **synthetic content**: no real prompts, paths, ids or
costs. Cover at least repeats, a broken line, a compaction (if the tool has
one), and a human prompt versus tool output. Assert totals you worked out by
hand, as `tests/test_claude_code_source.py` does. Then run:

```sh
python3 -m unittest discover -s tests -t . -v
```

`tests/test_adapter_boundary.py` fails if a vendor name leaks into the core.
