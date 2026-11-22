"""The Claude Code reference adapter, against synthetic fixtures."""

import os

from tests.helpers import BASIC, CLAUDE_FIXTURES, TempHome, cc_prompt, cc_reply

from session_health.events import Compaction, Prompt, SessionRef, Turn
from session_health.pipeline import refresh
from session_health.sources.claude_code import ClaudeCodeSource, folder_name
from session_health.state import SessionState, Store


class ClaudeCodeFixtureTests(TempHome):
    def setUp(self):
        super().setUp()
        self.src = ClaudeCodeSource()
        self.store = Store(self.home)

    def refresh(self, path):
        ref = SessionRef("claude-code", os.path.basename(path)[:-6], path)
        return refresh(self.src, self.store, ref, self.cfg)

    def test_basic_fixture_totals(self):
        # Expected values are worked out by hand in tests/fixtures/README.md.
        state, profile = self.refresh(BASIC)
        self.assertEqual((state.calls, state.prompts, state.compactions), (3, 2, 1))
        self.assertEqual((state.input_tokens, state.output_tokens), (23, 900))
        self.assertEqual((state.cache_read, state.cache_write), (20_000, 45_500))
        self.assertEqual((state.cold_restarts, state.rebuilt_tokens), (1, 24_000))
        self.assertEqual(state.cwd, "/home/dev/acme-app")
        self.assertEqual(profile.cache_ttl, 3600)          # 1h tier seen in the log
        self.assertEqual(profile.context_window, 200_000)

    def test_events_are_neutral_types(self):
        ref = SessionRef("claude-code", "sess-basic", BASIC)
        res = self.src.read(ref, 0, {}, self.cfg.first_read_max_bytes)
        kinds = [type(e) for e in res.events]
        self.assertEqual(kinds, [Prompt, Turn, Turn, Compaction, Prompt, Turn])

    def test_fixture_is_not_modified(self):
        before = os.stat(BASIC).st_mtime_ns
        self.refresh(BASIC)
        self.assertEqual(os.stat(BASIC).st_mtime_ns, before)

    def test_five_minute_tier_and_microsecond_timestamp(self):
        path = os.path.join(CLAUDE_FIXTURES, "-home-dev-acme-app", "sess-5m.jsonl")
        state, profile = self.refresh(path)
        self.assertEqual(state.calls, 1)
        self.assertEqual(profile.cache_ttl, 300)
        self.assertEqual(profile.cache_write_cost, 1.25)

    def test_discover_skips_subagent_logs(self):
        refs = self.src.discover(CLAUDE_FIXTURES)
        names = sorted(r.session_id for r in refs)
        self.assertEqual(names, ["sess-5m", "sess-basic"])

    def test_folder_name_matches_claude_code(self):
        self.assertEqual(folder_name("/home/dev/acme app.v2"), "-home-dev-acme-app-v2")


class ClaudeCodeIncrementalTests(TempHome):
    def setUp(self):
        super().setUp()
        self.src, self.store = ClaudeCodeSource(), Store(self.home)

    def run_refresh(self, path):
        return refresh(self.src, self.store, SessionRef("claude-code", "s", path), self.cfg)[0]

    def test_incremental_equals_full_and_skips_half_line(self):
        path = self.write_jsonl("s.jsonl", [cc_prompt(0), cc_reply(1, 1, cr=1000, cw=2000)])
        self.run_refresh(path)
        self.append_jsonl(path, [cc_prompt(2), cc_reply(2, 3, cr=3000, cw=500)])
        with open(path, "a") as f:
            f.write('{"type":"assistant","half')              # still being written
        state = self.run_refresh(path)
        self.assertEqual((state.calls, state.prompts), (2, 2))
        self.assertEqual(state.last["context"], 10 + 3000 + 500)

    def test_repeat_across_refreshes_counted_once(self):
        path = self.write_jsonl("s.jsonl", [cc_reply(1, 0, cw=5000)])
        self.run_refresh(path)
        self.append_jsonl(path, [cc_reply(1, 0, cw=5000, repeat=True)])
        self.assertEqual(self.run_refresh(path).calls, 1)

    def test_truncated_log_starts_over(self):
        path = self.write_jsonl("s.jsonl", [cc_reply(i, i, cw=100) for i in range(5)])
        self.assertEqual(self.run_refresh(path).calls, 5)
        self.write_jsonl("s.jsonl", [cc_reply(9, 9, cw=100)])        # replaced, shorter
        self.assertEqual(self.run_refresh(path).calls, 1)

    def test_first_read_of_huge_log_reads_tail_only(self):
        self.cfg["first_read_max_bytes"] = 2000
        path = self.write_jsonl("s.jsonl", [cc_reply(i, i, cw=100) for i in range(40)])
        state = self.run_refresh(path)
        self.assertTrue(state.partial)
        self.assertLess(state.calls, 40)


class ClaudeCodeStatusPayloadTests(TempHome):
    def test_payload_maps_to_neutral_facts(self):
        ref, facts = ClaudeCodeSource().from_status({
            "session_id": "abc", "transcript_path": "/tmp/abc.jsonl",
            "workspace": {"current_dir": "/home/dev/acme-app"},
            "model": {"id": "claude-opus-demo[1m]", "display_name": "Opus"},
            "cost": {"total_cost_usd": 1.25},
            "context_window": {"context_window_size": 1_000_000, "total_input_tokens": 42_000,
                               "current_usage": {"input_tokens": 1}},
            "rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": 99}}})
        self.assertEqual((ref.session_id, ref.path, ref.cwd), ("abc", "/tmp/abc.jsonl", "/home/dev/acme-app"))
        self.assertEqual(facts["cost_usd"], 1.25)
        self.assertEqual(facts["context_tokens"], 42_000)
        self.assertEqual(facts["rate_limit_pct"], 12)

    def test_profile_window_detection(self):
        src = ClaudeCodeSource()
        state = SessionState("claude-code", "s", None)
        self.assertEqual(src.profile("claude-sonnet-demo", {}, state).context_window, 200_000)
        self.assertEqual(src.profile("claude-opus-demo[1m]", {}, state).context_window, 1_000_000)
        state.peak_context = 300_000                    # only a 1M window can hold this
        self.assertEqual(src.profile("claude-x", {}, state).context_window, 1_000_000)
        self.assertEqual(src.profile("claude-x", {"context_window": 200_000}, state).context_window, 200_000)

    def test_autocompact_override_env(self):
        os.environ["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"] = "60"
        try:
            p = ClaudeCodeSource().profile(None, {}, SessionState("claude-code", "s", None))
        finally:
            del os.environ["CLAUDE_AUTOCOMPACT_PCT_OVERRIDE"]
        self.assertAlmostEqual(p.autocompact_fraction, 0.6)
