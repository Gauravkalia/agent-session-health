"""End to end through the launcher, as a status line would run it."""

import json
import os
import subprocess
import sys

from tests.helpers import BASIC, CLAUDE_FIXTURES, LAUNCHER, TempHome, cc_prompt, cc_reply, iso


class CliTests(TempHome):
    def run_cli(self, args, stdin="", extra_env=None):
        env = dict(os.environ, NO_COLOR="1", SESSION_HEALTH_WIDTH="200")
        env.update(extra_env or {})
        return subprocess.run([sys.executable, "-I", "-S", LAUNCHER] + args, input=stdin,
                              capture_output=True, text=True, env=env, timeout=30)

    def test_garbage_stdin_prints_fallback_not_traceback(self):
        r = self.run_cli(["statusline"], stdin="{not json")
        self.assertEqual(r.returncode, 0)
        self.assertTrue(r.stdout.startswith("session-health: "))
        self.assertNotIn("Traceback", r.stdout + r.stderr)

    def test_missing_transcript_still_renders(self):
        r = self.run_cli(["statusline"], json.dumps({"session_id": "s", "transcript_path": "/nope.jsonl"}))
        self.assertIn("ctx", r.stdout)

    def test_warm_cold_flip_and_herdr_feed(self):
        path = self.write_jsonl("live.jsonl", [cc_prompt(0), cc_reply(1, 1, cr=80_000, cw=500)])
        payload = json.dumps({"session_id": "live", "transcript_path": path,
                              "context_window": {"context_window_size": 200_000}})
        env = {"HC_TERMINAL_ID": "t9"}
        warm = self.run_cli(["statusline", "--now", iso(30)], payload, env)
        cold = self.run_cli(["statusline", "--now", iso(70)], payload, env)
        self.assertIn("● warm", warm.stdout)
        self.assertIn("○ cold", cold.stdout)
        self.assertIn("↳ cold cache", cold.stdout)
        feed = json.loads(self.run_cli(["herdr", "--targets", '[{"t":"t9","app":"claude-code"}]']).stdout)
        self.assertEqual((feed[0]["session_id"], feed[0]["how"]), ("live", "status-line"))
        self.assertEqual(feed[0]["context_window"], 200_000)

    def test_detail_json(self):
        r = self.run_cli(["detail", "--transcript", BASIC, "--json"])
        m = json.loads(r.stdout)
        self.assertEqual((m["calls"], m["prompts"], m["metrics_version"]), (3, 2, 1))

    def test_backfill_then_report(self):
        r = self.run_cli(["backfill", "--days", "100000", "--path", CLAUDE_FIXTURES])
        self.assertIn("2 session records", r.stdout)
        rep = self.run_cli(["report", "--all"])
        self.assertIn("Habits", rep.stdout)
        self.assertIn("acme-app", rep.stdout)

    def test_demo_and_herdr_demo(self):
        self.assertIn("cold cache", self.run_cli(["demo"]).stdout)
        feed = json.loads(self.run_cli(["herdr", "--demo", "--targets", '[{"t":"a"},{"t":"b"}]']).stdout)
        self.assertEqual([f["t"] for f in feed], ["a", "b"])

    def test_unknown_command_and_option(self):
        self.assertEqual(self.run_cli(["nope"]).returncode, 2)
        self.assertNotEqual(self.run_cli(["report", "--bogus"]).returncode, 0)
