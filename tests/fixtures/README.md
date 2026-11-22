# Test fixtures

All data here is synthetic, written by hand for the tests. No real sessions.

`claude_code/-home-dev-acme-app/sess-basic.jsonl` exercises every Claude Code rule:

| Line | What it tests | Counted |
|---|---|---|
| 1 | human prompt (`origin.kind == "human"`) | prompt 1 |
| 2-3 | one reply logged twice (same `message.id` + `requestId`) | turn 1, once: 20,000 cache write, 1h tier |
| 4 | tool result | not a prompt |
| 5 | reply reading the cache | turn 2: ctx 21,505 |
| 6 | `<synthetic>` model | skipped |
| 7 | sidechain (subagent) line | skipped |
| 8 | `isMeta` user line | not a prompt |
| 9 | broken JSON | skipped |
| 10 | `compact_boundary` | compaction 1 |
| 11 | human prompt (plain text, no `origin`) | prompt 2 |
| 12 | reply 2 h after the last one, writing 24,000 tokens | turn 3: a cold restart (gap > 1h TTL) |

Totals: 3 turns, 2 prompts, 1 compaction, 1 cold restart (24,000 re-written),
input 23, output 900, cache read 20,000, cache write 45,500.

`sess-basic/subagents/agent-1.jsonl` must not be discovered as a session.
`sess-5m.jsonl` writes the 5-minute cache tier and has a 6-digit timestamp fraction.
`example_jsonl/session.jsonl` is the invented format read by the example adapter.
