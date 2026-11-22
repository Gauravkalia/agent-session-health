"""The layers stay separate: the core works with any adapter, and knows no vendor."""

import os
import re

from tests.helpers import FIXTURES, ROOT, TempHome

from session_health.events import SessionRef
from session_health.metrics import compute
from session_health.pipeline import refresh
from session_health.sources import REGISTRY, get_source
from session_health.sources.base import Source
from session_health.sources.example_jsonl import ExampleJsonlSource
from session_health.state import Store

CORE = ["events.py", "state.py", "metrics.py", "pipeline.py", "config.py", "fmt.py"]


class BoundaryTests(TempHome):
    def test_core_modules_name_no_vendor_or_frontend(self):
        for name in CORE:
            with open(os.path.join(ROOT, "session_health", name)) as f:
                code = f.read()
            for word in ("claude", "anthropic", "herdr", "opus", "HC_TERMINAL"):
                self.assertIsNone(re.search(word, code, re.I), "%s mentions %r" % (name, word))

    def test_example_adapter_runs_through_the_core(self):
        src = ExampleJsonlSource()
        path = os.path.join(FIXTURES, "example_jsonl", "session.jsonl")
        state, profile = refresh(src, Store(self.home), SessionRef(src.name, "ex", path), self.cfg)
        self.assertEqual((state.calls, state.prompts, state.compactions), (2, 2, 1))
        m = compute(state, profile, state.last_ts + 60, self.cfg)
        self.assertEqual(m["context_window"], 128_000)
        self.assertIsNone(m["compact_at"])                 # profile says unknown
        self.assertFalse(any("small replies" in h for h in m["hints"]))

    def test_example_adapter_is_not_registered(self):
        self.assertNotIn("example-jsonl", REGISTRY)

    def test_registry_loads_lazily_and_rejects_unknown(self):
        self.assertEqual(get_source("claude-code").name, "claude-code")
        with self.assertRaises(SystemExit):
            get_source("no-such-tool")

    def test_base_class_requires_read_and_profile(self):
        s = Source()
        with self.assertRaises(NotImplementedError):
            s.read(None, 0, {}, 1)
        with self.assertRaises(NotImplementedError):
            s.profile(None, {}, None)
        with self.assertRaises(NotImplementedError):
            s.from_status({})
        self.assertEqual(s.discover(), [])
