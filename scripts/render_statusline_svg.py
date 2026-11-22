#!/usr/bin/env python3
"""Render the demo status lines to docs/images/statusline.svg (synthetic data only).

Runs the real renderer on session_health.demo's made-up sessions and converts
its ANSI colours to SVG, so the README image always matches the code.
Usage: python3 scripts/render_statusline_svg.py
"""

import os
import re
import sys
from html import escape

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from session_health import config, demo  # noqa: E402
from session_health.frontends import statusline  # noqa: E402

COLORS = {"32": "#7ee787", "33": "#e3b341", "31": "#ff7b72", "2": "#8b949e", None: "#e6edf3"}
CHAR_W, LINE_H, PAD, WIDTH_COLS = 8.0, 20, 18, 112   # CHAR_W: advance of a 13px monospace glyph, with slack
LABELS = {"cold": "back after a break", "warm": "mid-task", "near-full": "context filling up"}


def spans(line):
    """ANSI text -> [(colour code or None, text)]."""
    out, code = [], None
    for part in re.split(r"(\033\[[0-9;]*m)", line):
        m = re.match(r"\033\[([0-9;]*)m", part)
        if m:
            code = None if m.group(1) in ("0", "") else m.group(1)
        elif part:
            out.append((code, part))
    return out


def main():
    cfg = config.Config(config.DEFAULTS)
    rows = []                                  # (kind, content)
    for name in demo.SCENARIOS:
        rows.append(("label", "# " + LABELS.get(name, name)))
        for line in statusline.render(demo.build(name, cfg), WIDTH_COLS, True, cfg).split("\n"):
            rows.append(("ansi", line))
        rows.append(("gap", ""))
    rows.pop()
    longest = max(statusline.visible_len(c) for k, c in rows if k != "gap")
    width = int(PAD * 2 + CHAR_W * longest + 24)
    height = PAD * 2 + 28 + LINE_H * len(rows)
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
           'role="img" aria-label="session-health status line examples (synthetic data)">' % (width, height, width, height),
           '<rect width="100%" height="100%" rx="10" fill="#0d1117"/>',
           '<circle cx="20" cy="18" r="5.5" fill="#ff5f56"/><circle cx="38" cy="18" r="5.5" fill="#ffbd2e"/>'
           '<circle cx="56" cy="18" r="5.5" fill="#27c93f"/>',
           '<g font-family="ui-monospace,SFMono-Regular,Menlo,Consolas,monospace" font-size="13">']
    y = PAD + 28 + 14
    for kind, content in rows:
        if kind == "label":
            svg.append('<text x="%d" y="%d" fill="#6e7681">%s</text>' % (PAD, y, escape(content)))
        elif kind == "ansi":
            x = PAD
            parts = []
            for code, text in spans(content):
                parts.append('<tspan x="%.1f" fill="%s" xml:space="preserve">%s</tspan>'
                             % (x, COLORS.get(code, COLORS[None]), escape(text)))
                x += CHAR_W * len(text)
            svg.append('<text y="%d">%s</text>' % (y, "".join(parts)))
        y += LINE_H
    svg += ["</g>", "</svg>"]
    out = os.path.join(ROOT, "docs", "images", "statusline.svg")
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(svg) + "\n")
    print(out)


if __name__ == "__main__":
    main()
