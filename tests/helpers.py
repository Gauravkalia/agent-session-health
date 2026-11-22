"""Shared test helpers. Every test gets its own temporary data home."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(ROOT, "tests", "fixtures")
CLAUDE_FIXTURES = os.path.join(FIXTURES, "claude_code")
BASIC = os.path.join(CLAUDE_FIXTURES, "-home-dev-acme-app", "sess-basic.jsonl")
LAUNCHER = os.path.join(ROOT, "session-health")

if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from session_health import config  # noqa: E402

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


def iso(minutes: float) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def epoch(minutes: float) -> float:
    return (T0 + timedelta(minutes=minutes)).timestamp()


def cc_reply(i, minute, inp=10, out=100, cr=0, cw=0, model="claude-sonnet-demo", tier="1h", repeat=False):
    """A Claude Code assistant line (dict)."""
    tiers = {"ephemeral_1h_input_tokens": cw if tier == "1h" else 0,
             "ephemeral_5m_input_tokens": cw if tier == "5m" else 0}
    return {"type": "assistant", "uuid": "a%d%s" % (i, "-again" if repeat else ""), "requestId": "r%d" % i,
            "timestamp": iso(minute), "cwd": "/home/dev/acme-app",
            "message": {"id": "m%d" % i, "model": model,
                        "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr,
                                  "cache_creation_input_tokens": cw, "cache_creation": tiers}}}


def cc_prompt(minute, text="go on"):
    return {"type": "user", "timestamp": iso(minute), "origin": {"kind": "human"},
            "message": {"role": "user", "content": text}}


class TempHome(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="session-health-test-")
        self.home = os.path.join(self.tmp, "data")
        self._env = {k: os.environ.get(k) for k in ("SESSION_HEALTH_HOME", "SESSION_HEALTH_CONFIG", "HC_TERMINAL_ID")}
        os.environ["SESSION_HEALTH_HOME"] = self.home
        os.environ["SESSION_HEALTH_CONFIG"] = os.path.join(self.tmp, "no-config.json")
        os.environ.pop("HC_TERMINAL_ID", None)
        self.cfg = config.load()

    def tearDown(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_jsonl(self, name, entries, raw_tail=""):
        path = os.path.join(self.tmp, name)
        with open(path, "w") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
            f.write(raw_tail)
        return path

    def append_jsonl(self, path, entries):
        with open(path, "a") as f:
            for e in entries:
                f.write(json.dumps(e) + "\n")
