"""Status-line renderer: metrics -> one line (plus a hint line when one fires).

Segments carry a priority; on a narrow pane the least important drop first, and
cache state plus context always stay. Colour is plain ANSI and off when
``NO_COLOR`` is set, ``SESSION_HEALTH_COLOR=0`` or ``TERM=dumb``.
"""

from __future__ import annotations

import os

from session_health import fmt

GREEN, YELLOW, RED, DIM = "32", "33", "31", "2"


def _paint(on: bool):
    return (lambda code, s: "\033[%sm%s\033[0m" % (code, s)) if on else (lambda code, s: s)


def visible_len(s: str) -> int:
    """Length without ANSI escape sequences."""
    n, i = 0, 0
    while i < len(s):
        if s[i] == "\033":
            j = s.find("m", i)
            i = (j + 1) if j >= 0 else len(s)
            continue
        n += 1
        i += 1
    return n


def render(m: dict, width: int, color: bool, cfg) -> str:
    p = _paint(color)
    sep = p(DIM, " │ ")
    segs = []                       # (priority: lower is kept longer, text)

    if m["warm"] is None:
        segs.append((0, p(DIM, "○ new")))
    elif m["warm"]:
        segs.append((0, p(GREEN, "● warm %s" % fmt.duration(m["warm_seconds_left"]))))
    else:
        segs.append((0, p(RED, "○ cold %s" % fmt.duration(m["idle_seconds"]))))

    pct = m["context_pct"]
    band = GREEN if pct < cfg.context_warn_pct else YELLOW if pct < cfg.context_high_pct else RED
    segs.append((0, p(band, "ctx %s/%s %d%%" % (fmt.tokens(m["context_tokens"]),
                                                  fmt.tokens(m["context_window"]), round(pct * 100)))))
    if m["growth_per_prompt"]:
        left = m["prompts_left"]
        tail = " ~%d left" % left if left is not None and left < 1000 else ""
        segs.append((2, p(DIM, "+%s/prompt%s" % (fmt.tokens(m["growth_per_prompt"]), tail))))
    if isinstance(m["cost_usd"], (int, float)):
        burn = " $%.2f/h" % m["cost_per_hour"] if m["cost_per_hour"] else ""
        segs.append((1, "$%.2f%s" % (m["cost_usd"], p(DIM, burn))))
    if m["cache_hit_share"] is not None:
        color_hit = GREEN if m["cache_hit_share"] >= cfg.low_hit_share else YELLOW
        segs.append((3, p(color_hit, "hit %d%%" % round(m["cache_hit_share"] * 100))))
    if m["cold_restarts"]:
        segs.append((3, p(YELLOW, "%d cold" % m["cold_restarts"])))
    if m["compactions"]:
        segs.append((2, p(YELLOW, "%d× compact" % m["compactions"])))
    segs.append((4, p(DIM, "%dp %s" % (m["prompts"], fmt.duration(m["age_seconds"])))))
    if isinstance(m["rate_limit_pct"], (int, float)):
        color_rl = RED if m["rate_limit_pct"] >= cfg.rate_limit_warn_pct else DIM
        segs.append((3, p(color_rl, "5h %d%%" % m["rate_limit_pct"])))

    while len(segs) > 1 and visible_len(sep.join(s for _, s in segs)) > width:
        worst = max(range(len(segs)), key=lambda i: (segs[i][0], i))
        if segs[worst][0] == 0:
            break
        segs.pop(worst)
    lines = [sep.join(s for _, s in segs)]
    if m["hints"]:
        hint = "↳ " + m["hints"][0]
        if len(hint) > width:
            hint = hint[:max(1, width - 1)] + "…"
        lines.append(p(YELLOW, hint))
    return "\n".join(lines)


def terminal_width(default: int) -> int:
    for key in ("SESSION_HEALTH_WIDTH", "COLUMNS"):
        value = os.environ.get(key, "")
        if value.isdigit() and int(value) > 0:
            return int(value)
    try:
        fd = os.open("/dev/tty", os.O_RDONLY)
        try:
            return os.get_terminal_size(fd).columns
        finally:
            os.close(fd)
    except OSError:
        return default


def use_color() -> bool:
    if os.environ.get("NO_COLOR") or os.environ.get("SESSION_HEALTH_COLOR") == "0":
        return False
    return os.environ.get("TERM", "") != "dumb"
