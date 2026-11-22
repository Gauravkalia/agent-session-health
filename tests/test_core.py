"""Core state, metrics and hints, driven by neutral events only."""

import json
import os

from tests.helpers import TempHome, epoch

from session_health import config
from session_health.events import Compaction, ModelProfile, Prompt, Turn
from session_health.metrics import compute
from session_health.state import SessionState, Store

PROFILE = ModelProfile(context_window=200_000, cache_ttl=3600, autocompact_fraction=0.835,
                       cache_write_cost=2.0, cache_read_cost=0.1)


def turn(minute, ctx=0, cw=0, out=100, model="m-large"):
    return Turn(epoch(minute), model, 10, out, cache_read=max(0, ctx - cw - 10), cache_write=cw)


class StateTests(TempHome):
    def test_cold_restart_needs_gap_and_big_rewrite(self):
        s = SessionState("t", "s", None)
        s.apply([turn(0, ctx=120_000, cw=120_000), turn(30, ctx=121_000, cw=1000)], 3600, self.cfg)
        self.assertEqual(s.cold_restarts, 0)                       # warm resume
        s.apply([turn(120, ctx=122_000, cw=121_000)], 3600, self.cfg)
        self.assertEqual((s.cold_restarts, s.rebuilt_tokens), (1, 121_000))

    def test_turn_ttl_overrides_default(self):
        s = SessionState("t", "s", None)
        t = turn(0, ctx=50_000, cw=50_000)
        t.cache_ttl = 300
        s.apply([t, turn(10, ctx=51_000, cw=50_500)], 3600, self.cfg)
        self.assertEqual(s.cold_restarts, 1)                       # 10 min > 5 min TTL

    def test_compaction_resets_growth(self):
        s = SessionState("t", "s", None)
        s.apply([turn(0, ctx=10_000), Prompt(epoch(1)), turn(2, ctx=20_000), Compaction(epoch(3))], 3600, self.cfg)
        self.assertEqual((s.compactions, s.prompt_context), (1, []))

    def test_store_round_trip(self):
        store = Store(self.home)
        s = SessionState("t", "abc", "/x.jsonl")
        s.apply([turn(0, ctx=5000, cw=5000)], 3600, self.cfg)
        store.save(s)
        from session_health.events import SessionRef
        back = store.load(SessionRef("t", "abc", "/x.jsonl"))
        self.assertEqual((back.calls, back.cache_write), (1, 5000))
        self.assertEqual([x.session_id for x in store.all()], ["abc"])


class MetricsTests(TempHome):
    def state(self, events):
        s = SessionState("t", "s", None)
        s.apply(events, 3600, self.cfg)
        return s

    def test_warm_then_cold_at_ttl(self):
        s = self.state([Prompt(epoch(0)), turn(1, ctx=120_000, cw=120_000)])
        warm = compute(s, PROFILE, epoch(1) + 59 * 60, self.cfg)
        cold = compute(s, PROFILE, epoch(1) + 61 * 60, self.cfg)
        self.assertTrue(warm["warm"])
        self.assertAlmostEqual(warm["warm_seconds_left"], 60, delta=1)
        self.assertFalse(cold["warm"])
        self.assertTrue(cold["hints"][0].startswith("cold cache"))
        self.assertIn("~20× a cached read", cold["hints"][0])

    def test_growth_and_prompts_left(self):
        events, ctx = [], 0
        for i in range(6):
            ctx += 20_000
            events += [Prompt(epoch(i * 2)), turn(i * 2 + 1, ctx=ctx, cw=990)]
        m = compute(self.state(events), PROFILE, epoch(12), self.cfg)
        self.assertAlmostEqual(m["growth_per_prompt"], 20_000, delta=1)
        self.assertEqual(m["prompts_left"], int((167_000 - m["context_tokens"]) / 20_000))

    def test_no_autocompact_means_no_projection(self):
        events = [x for i in range(4) for x in (Prompt(epoch(i)), turn(i + 0.5, ctx=10_000 * (i + 1)))]
        p = ModelProfile(context_window=100_000, cache_ttl=300)
        m = compute(self.state(events), p, epoch(5), self.cfg)
        self.assertIsNone(m["prompts_left"])
        self.assertIsNone(m["rewrite_cost_ratio"])

    def test_handoff_hint(self):
        m = compute(self.state([turn(0, ctx=150_000)]), PROFILE, epoch(1), self.cfg)
        self.assertTrue(any("handoff" in h for h in m["hints"]))

    def test_big_model_hint_only_when_profile_enables_it(self):
        s = self.state([turn(i, ctx=5000, out=50, model="vendor-opus-x") for i in range(10)])
        off = compute(s, PROFILE, epoch(11), self.cfg)
        on_profile = ModelProfile(200_000, 3600, 0.835, big_model_marker="opus")
        on = compute(s, on_profile, epoch(11), self.cfg)
        self.assertFalse(any("small replies" in h for h in off["hints"]))
        self.assertTrue(any("Opus on small replies" in h for h in on["hints"]))

    def test_live_facts_win_when_fresher(self):
        s = self.state([turn(0, ctx=50_000)])
        s.facts = {"context_tokens": 60_000, "at": epoch(1), "cost_usd": 2.0}
        m = compute(s, PROFILE, epoch(30), self.cfg)
        self.assertEqual(m["context_tokens"], 60_000)
        self.assertEqual(m["cost_usd"], 2.0)


class ConfigTests(TempHome):
    def test_user_file_overrides_and_bad_values_ignored(self):
        with open(os.environ["SESSION_HEALTH_CONFIG"], "w") as f:
            json.dump({"handoff_pct": 0.6, "few_prompts_left": "lots", "nope": 1,
                       "report_exclude_projects": ["scratch"]}, f)
        cfg = config.load()
        self.assertEqual(cfg.handoff_pct, 0.6)
        self.assertEqual(cfg.few_prompts_left, 5)
        self.assertEqual(cfg.report_exclude_projects, ["scratch"])
        self.assertNotIn("nope", cfg)

    def test_broken_file_falls_back(self):
        with open(os.environ["SESSION_HEALTH_CONFIG"], "w") as f:
            f.write("{not json")
        self.assertEqual(config.load(), config.DEFAULTS)
