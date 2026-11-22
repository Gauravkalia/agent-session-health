"""Renderers and the herdr adapter."""

import os

from tests.helpers import BASIC, TempHome

from session_health import demo
from session_health.events import SessionRef
from session_health.frontends import herdr, report, statusline
from session_health.sources import get_source


class StatuslineTests(TempHome):
    def test_narrow_width_keeps_cache_and_context(self):
        m = demo.build("warm", self.cfg)
        line = statusline.render(m, 40, False, self.cfg).split("\n")[0]
        self.assertIn("warm", line)
        self.assertIn("ctx", line)
        self.assertLessEqual(len(line), 40)

    def test_wide_width_shows_everything_and_hint_line(self):
        out = statusline.render(demo.build("cold", self.cfg), 200, False, self.cfg)
        first, hint = out.split("\n")
        for part in ("cold", "ctx", "$7.40", "hit", "5h"):
            self.assertIn(part, first)
        self.assertTrue(hint.startswith("↳ cold cache"))

    def test_colour_codes_only_when_enabled(self):
        m = demo.build("warm", self.cfg)
        self.assertIn("\033[", statusline.render(m, 200, True, self.cfg))
        self.assertNotIn("\033[", statusline.render(m, 200, False, self.cfg))
        self.assertEqual(statusline.visible_len("\033[32mab\033[0m"), 2)


class HerdrTests(TempHome):
    def test_terminal_map_written_only_inside_herdr(self):
        ref = SessionRef("claude-code", "sess-basic", BASIC, "/home/dev/acme-app")
        herdr.remember_terminal(self.home, ref)
        self.assertFalse(os.path.exists(os.path.join(self.home, "terminals")))
        os.environ["HC_TERMINAL_ID"] = "t7"
        herdr.remember_terminal(self.home, ref)
        found = herdr.resolve(self.home, {"t": "t7", "app": "claude-code"}, get_source)
        self.assertEqual((found[1].session_id, found[2]), ("sess-basic", "status-line"))

    def test_unknown_app_is_ignored(self):
        self.assertIsNone(herdr.resolve(self.home, {"t": "t1", "app": "other-agent"}, get_source))


class ReportTests(TempHome):
    def rows(self):
        base = {"source": "x", "session_id": "s", "start": 0, "end": 1_767_261_600, "duration": 600,
                "model": "m", "prompts": 4, "peak_context": 50_000, "peak_pct": 0.25, "compactions": 0,
                "cold_restarts": 1, "rebuilt_tokens": 40_000, "cache_hit_share": 0.9, "cost_usd": 1.0,
                "big_model": False, "partial": False}
        return [dict(base, project="app", calls=10), dict(base, project="helper", calls=1),
                dict(base, project="scratch", calls=12)]

    def test_select_filters_one_shot_and_excluded(self):
        self.cfg["report_exclude_projects"] = ["scratch"]
        self.assertEqual([r["project"] for r in report.select(self.rows(), self.cfg, False, 10)], ["app"])
        self.assertEqual(len(report.select(self.rows(), self.cfg, True, 10)), 3)

    def test_render_has_habits(self):
        text = report.render(report.select(self.rows(), self.cfg, True, 10), self.cfg)
        self.assertIn("Habits", text)
        self.assertIn("cold restarts", text)
