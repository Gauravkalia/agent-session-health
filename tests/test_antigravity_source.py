"""Antigravity adapter, against synthetic databases built with the real table layout."""

import os
import sqlite3

from tests.helpers import TempHome, epoch

from session_health.events import Compaction, Prompt, SessionRef, Turn
from session_health.frontends import herdr
from session_health.metrics import compute
from session_health.pipeline import refresh
from session_health.sources import get_source
from session_health.sources.antigravity import AntigravitySource
from session_health.state import Store


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def pb(*fields):
    """(number, int | bytes) pairs -> protobuf bytes."""
    out = b""
    for num, value in fields:
        if isinstance(value, int):
            out += _varint(num << 3) + _varint(value)
        else:
            out += _varint(num << 3 | 2) + _varint(len(value)) + value
    return out


def ts(minutes):
    return pb((1, int(epoch(minutes))))


def prompt(minute):
    return 14, pb((1, ts(minute)))


def reply(minute, inp, cached, out=200, done=True):
    usage = pb((1, 1532), (2, inp), (3, out), (5, cached))
    return 15, pb((1, ts(minute)), (8, ts(minute + 0.1)), *([(9, usage)] if done else []))


def tool(minute):
    return 132, pb((1, ts(minute)))


def compaction(minute):
    return 23, pb((1, ts(minute)))


def make_db(path, steps, workspace="/home/dev/acme-app"):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE steps (idx integer PRIMARY KEY, step_type integer NOT NULL DEFAULT 0,"
               " status integer NOT NULL DEFAULT 0, metadata blob, step_payload blob)")
    db.execute("CREATE TABLE trajectory_metadata_blob (id text DEFAULT 'main' PRIMARY KEY, data blob)")
    uri = ("file://" + workspace.replace(" ", "%20")).encode()
    db.execute("INSERT INTO trajectory_metadata_blob VALUES ('main', ?)", (pb((1, pb((1, uri), (2, uri))), (7, uri)),))
    add_steps(db, steps)
    db.close()


def add_steps(db, steps, start=0):
    for i, (step_type, meta) in enumerate(steps, start):
        db.execute("INSERT INTO steps (idx, step_type, status, metadata) VALUES (?, ?, 3, ?)", (i, step_type, meta))
    db.commit()


class _Base(TempHome):
    def setUp(self):
        super().setUp()
        self.root = os.path.join(self.home, "conversations")
        os.makedirs(self.root)
        os.environ["SESSION_HEALTH_ANTIGRAVITY_DIR"] = self.root
        self.addCleanup(os.environ.pop, "SESSION_HEALTH_ANTIGRAVITY_DIR", None)
        self.src = AntigravitySource()

    def db(self, name, steps, workspace="/home/dev/acme-app"):
        path = os.path.join(self.root, name + ".db")
        make_db(path, steps, workspace)
        return path


class AntigravityTests(_Base):
    def test_reads_prompts_replies_and_compaction(self):
        path = self.db("conv-a", [prompt(0), reply(0.2, 3000, 7000), tool(0.3), reply(0.5, 500, 10_000),
                                  prompt(5), reply(5.2, 800, 11_000), compaction(6), reply(6.5, 4000, 0)])
        res = self.src.read(SessionRef("antigravity", "conv-a", path), 0, {}, 0)
        kinds = [type(e).__name__ for e in res.events]
        self.assertEqual(kinds, ["Prompt", "Turn", "Turn", "Prompt", "Turn", "Compaction", "Turn"])
        turn = res.events[2]
        self.assertEqual((turn.input_tokens, turn.cache_read, turn.output_tokens, turn.context),
                         (500, 10_000, 200, 10_500))
        self.assertEqual(res.offset, 8)
        self.assertEqual(res.cwd, os.path.realpath("/home/dev/acme-app"))

    def test_incremental_and_waits_for_unfinished_reply(self):
        path = self.db("conv-b", [prompt(0), reply(0.2, 3000, 7000), reply(0.4, 100, 9000, done=False)])
        ref, cursor = SessionRef("antigravity", "conv-b", path), {}
        first = self.src.read(ref, 0, cursor, 0)
        self.assertEqual((len(first.events), first.offset), (2, 2))
        db = sqlite3.connect(path)
        db.execute("UPDATE steps SET metadata = ? WHERE idx = 2", (reply(0.4, 100, 9000)[1],))
        add_steps(db, [prompt(3), reply(3.2, 50, 9500)], start=3)
        db.close()
        second = self.src.read(ref, first.offset, cursor, 0)
        self.assertEqual([type(e) for e in second.events], [Turn, Prompt, Turn])
        self.assertEqual(second.offset, 5)

    def test_replaced_database_restarts(self):
        path = self.db("conv-c", [prompt(0), reply(0.2, 3000, 7000)])
        res = self.src.read(SessionRef("antigravity", "conv-c", path), 10, {"cwd": "x"}, 0)
        self.assertTrue(res.restarted)
        self.assertEqual(len(res.events), 2)

    def test_through_the_core(self):
        path = self.db("conv-d", [prompt(0), reply(0.2, 3000, 7000), prompt(2), reply(2.2, 500, 12_000),
                                  prompt(4), reply(4.2, 600, 15_000)])
        state, profile = refresh(self.src, Store(self.home), SessionRef("antigravity", "conv-d", path), self.cfg)
        m = compute(state, profile, epoch(4.5), self.cfg)
        self.assertEqual((m["context_tokens"], m["context_window"], m["prompts"], m["calls"]),
                         (15_600, 1_048_576, 3, 3))
        self.assertTrue(m["warm"])
        self.assertIsNone(m["compact_at"])
        self.assertIsNone(m["rewrite_cost_ratio"])

    def test_for_folder_picks_newest_with_a_typed_prompt(self):
        old = self.db("conv-old", [prompt(0), reply(0.2, 100, 0)])
        helper = self.db("conv-helper", [tool(0), reply(0.2, 100, 0)])
        self.db("conv-other", [prompt(0), reply(0.2, 100, 0)], workspace="/home/dev/other")
        os.utime(old, (1, 1))
        os.utime(helper, (2, 2))
        ref = self.src.for_folder("/home/dev/acme-app")
        self.assertEqual(ref.session_id, "conv-old")
        self.assertIsNone(self.src.for_folder("/home/dev/nowhere"))
        self.assertEqual(len(self.src.discover()), 3)

    def test_herdr_maps_antigravity_panes(self):
        self.db("conv-e", [prompt(0), reply(0.2, 100, 0)])
        real, herdr._foreground_pid = herdr._foreground_pid, lambda terminal: None   # no live herdr in tests
        self.addCleanup(setattr, herdr, "_foreground_pid", real)
        found = herdr.resolve(self.home, {"t": "t9", "app": "antigravity", "cwd": "/home/dev/acme-app"}, get_source)
        self.assertEqual((found[1].session_id, found[2]), ("conv-e", "newest-in-folder"))

    def test_garbage_metadata_is_skipped(self):
        path = self.db("conv-f", [(15, b"\xff\xff\xff"), (14, b"\x0a\x05\x08"), prompt(1)])
        res = self.src.read(SessionRef("antigravity", "conv-f", path), 0, {}, 0)
        self.assertEqual([type(e) for e in res.events][-1], Prompt)
        self.assertNotIn(Compaction, [type(e) for e in res.events])


class AntigravityProcessTests(_Base):
    def log(self, name, pid, ids):
        folder = os.path.join(self.home, "log")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w") as f:
            f.write("I1208 10:34:47.745242 25 server.go:3071] Starting language server process with pid %d\n" % pid)
            for sid in ids:
                f.write("I1208 10:35:00.000000 30 cascade.go:1] working on %s\n" % sid)

    def test_for_process_picks_the_last_conversation_its_log_names(self):
        a = "11111111-1111-4111-8111-111111111111"
        b = "22222222-2222-4222-8222-222222222222"
        helper = "33333333-3333-4333-8333-333333333333"
        self.db(a, [prompt(0), reply(0.2, 100, 0)])
        self.db(b, [prompt(0), reply(0.2, 100, 0)])
        self.db(helper, [tool(0), reply(0.2, 100, 0)])
        self.log("cli-20261208_100000.log", 4242, [a, b, a, helper, "44444444-4444-4444-8444-444444444444"])
        self.log("cli-20261208_110000.log", 5151, [b])
        self.assertEqual(self.src.for_process(4242).session_id, a)
        self.assertEqual(self.src.for_process(5151).session_id, b)
        self.assertIsNone(self.src.for_process(9999))

    def test_reused_pid_uses_the_newest_log(self):
        a = "11111111-1111-4111-8111-111111111111"
        b = "22222222-2222-4222-8222-222222222222"
        self.db(a, [prompt(0)])
        self.db(b, [prompt(0)])
        self.log("cli-20261201_100000.log", 4242, [a])
        self.log("cli-20261208_100000.log", 4242, [b])
        self.assertEqual(self.src.for_process(4242).session_id, b)
