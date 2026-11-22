"""Command line: ``session-health <command> [options]``.

statusline [--source NAME] [--now TIME] [--no-save]
    Read a status payload on stdin, print one or two lines. Never raises.
detail [--source NAME] [--transcript PATH | --cwd DIR] [--json] [--now TIME]
    One session, now. --json prints the metrics dict any UI can consume.
herdr --targets JSON [--demo]
    JSON feed for the herdr panel.
report [-n N] [--all] [--json]
    Habits across stored sessions.
backfill [--source NAME] [--days N] [--path DIR]
    Build session records from past logs (read-only on the tool's files).
demo
    Status lines for synthetic sessions.

A hand-rolled parser instead of argparse keeps the status line's start-up fast.
"""

from __future__ import annotations

import json
import os
import sys
import time

from session_health import __version__
from session_health import config as config_mod

USAGE = __doc__.split("\n\n", 1)[1].rsplit("\n\n", 1)[0]


def parse_args(argv: list, flags: set, options: set) -> dict:
    """``--flag`` -> True, ``--opt value`` -> value. Unknown names raise SystemExit."""
    out, i = {}, 0
    while i < len(argv):
        arg = argv[i]
        if arg in flags:
            out[arg] = True
        elif arg in options and i + 1 < len(argv):
            out[arg] = argv[i + 1]
            i += 1
        else:
            raise SystemExit("unexpected argument %r\n\n%s" % (arg, USAGE))
        i += 1
    return out


def _now(args: dict) -> float:
    if "--now" not in args:
        return time.time()
    from session_health.fmt import parse_iso
    value = args["--now"]
    ts = parse_iso(value)
    return ts if ts is not None else float(value)


def _store():
    from session_health.state import Store
    return Store(config_mod.data_home())


# -- commands ------------------------------------------------------------------

def cmd_statusline(argv: list) -> int:
    try:
        args = parse_args(argv, {"--no-save"}, {"--source", "--now"})
        from session_health.frontends import herdr, statusline
        from session_health.metrics import compute
        from session_health.pipeline import refresh
        from session_health.sources import get_source

        cfg = config_mod.load()
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        source = get_source(args.get("--source"))
        ref, facts = source.from_status(payload)
        store = _store()
        state, profile = refresh(source, store, ref, cfg, facts, save="--no-save" not in args)
        if "--no-save" not in args:
            herdr.remember_terminal(store.home, ref)
        m = compute(state, profile, _now(args), cfg)
        sys.stdout.write(statusline.render(m, statusline.terminal_width(cfg.default_width),
                                           statusline.use_color(), cfg) + "\n")
    except BaseException as exc:          # a status line must never show a traceback
        if isinstance(exc, KeyboardInterrupt):
            raise
        sys.stdout.write("session-health: %s\n" % type(exc).__name__)
        if os.environ.get("SESSION_HEALTH_DEBUG"):
            import traceback
            traceback.print_exc(file=sys.stderr)
    return 0


def cmd_detail(argv: list) -> int:
    args = parse_args(argv, {"--json", "--no-save"}, {"--source", "--transcript", "--cwd", "--now"})
    from session_health.events import SessionRef
    from session_health.frontends import statusline
    from session_health.metrics import compute
    from session_health.pipeline import refresh
    from session_health.sources import get_source

    cfg = config_mod.load()
    source = get_source(args.get("--source"))
    if "--transcript" in args:
        path = args["--transcript"]
        ref = SessionRef(source.name, os.path.splitext(os.path.basename(path))[0], path)
    else:
        ref = source.for_folder(args.get("--cwd") or os.getcwd())
        if ref is None:
            print("no session found for this folder", file=sys.stderr)
            return 1
    state, profile = refresh(source, _store(), ref, cfg, save="--no-save" not in args)
    m = compute(state, profile, _now(args), cfg)
    if "--json" in args:
        print(json.dumps(m))
        return 0
    print(statusline.render(m, statusline.terminal_width(cfg.default_width), statusline.use_color(), cfg))
    for hint in m["hints"][1:]:
        print("  ↳ " + hint)
    return 0


def cmd_herdr(argv: list) -> int:
    args = parse_args(argv, {"--demo"}, {"--targets", "--now"})
    from session_health.frontends import herdr
    from session_health.metrics import compute
    from session_health.pipeline import refresh
    from session_health.sources import get_source

    cfg = config_mod.load()
    targets = json.loads(args.get("--targets") or "[]")
    out = []
    if "--demo" in args:
        from session_health import demo
        names = list(demo.SCENARIOS)
        for i, t in enumerate(targets):
            m = demo.build(names[i % len(names)], cfg)
            m.update({"t": t.get("t"), "how": "demo"})
            out.append(m)
        print(json.dumps(out))
        return 0
    store, now = _store(), _now(args)
    for t in targets:
        try:
            found = herdr.resolve(store.home, t, get_source)
            if not found:
                out.append({"t": t.get("t"), "error": "no session found"})
                continue
            source, ref, how = found
            state, profile = refresh(source, store, ref, cfg)
            m = compute(state, profile, now, cfg)
            m.update({"t": t.get("t"), "how": how})
            out.append(m)
        except Exception as exc:
            out.append({"t": t.get("t"), "error": type(exc).__name__})
    print(json.dumps(out))
    return 0


def cmd_report(argv: list) -> int:
    args = parse_args(argv, {"--all", "--json"}, {"-n"})
    from session_health.frontends import report
    from session_health.sources import REGISTRY, get_source

    cfg = config_mod.load()
    sources, rows = {}, []
    for state in _store().all():
        if state.source not in REGISTRY:
            continue
        source = sources.setdefault(state.source, get_source(state.source))
        model_id = (state.facts or {}).get("model_id") or (state.last or {}).get("model")
        rows.append(report.summarize(state, source.profile(model_id, state.facts or {}, state)))
    rows = report.select(rows, cfg, "--all" in args, int(args.get("-n", 20)))
    print(json.dumps(rows, indent=1) if "--json" in args else report.render(rows, cfg))
    return 0


def cmd_backfill(argv: list) -> int:
    args = parse_args(argv, set(), {"--source", "--days", "--path"})
    from session_health.pipeline import refresh
    from session_health.sources import get_source

    cfg = config_mod.load()
    source = get_source(args.get("--source"))
    store = _store()
    since = time.time() - float(args.get("--days", 30)) * 86400
    count = 0
    for ref in source.discover(args.get("--path"), since):
        state, _ = refresh(source, store, ref, cfg)
        count += 1 if state.calls else 0
    print("backfill: %d session records in %s" % (count, os.path.join(store.home, "sessions")))
    return 0


def cmd_demo(argv: list) -> int:
    parse_args(argv, set(), set())
    from session_health import demo
    from session_health.frontends import statusline

    cfg = config_mod.load()
    width = statusline.terminal_width(cfg.default_width)
    for name in demo.SCENARIOS:
        print("%s:\n%s\n" % (name, statusline.render(demo.build(name, cfg), width, statusline.use_color(), cfg)))
    return 0


COMMANDS = {"statusline": cmd_statusline, "detail": cmd_detail, "herdr": cmd_herdr,
            "report": cmd_report, "backfill": cmd_backfill, "demo": cmd_demo}


def main(argv: list) -> int:
    if not argv or argv[0] in ("-h", "--help", "help"):
        print("session-health %s\n\n%s" % (__version__, USAGE))
        return 0
    if argv[0] == "--version":
        print(__version__)
        return 0
    command = COMMANDS.get(argv[0])
    if command is None:
        print("unknown command %r\n\n%s" % (argv[0], USAGE), file=sys.stderr)
        return 2
    return command(argv[1:])


def run() -> None:
    """Console-script entry point (``pip install`` creates ``session-health``)."""
    sys.exit(main(sys.argv[1:]))
