#!/bin/sh
# Install agent-session-health from this checkout:
#   1. registers the status line in ~/.claude/settings.json (backup first, prints the diff)
#   2. copies the herdr panel to ~/.config/herdr-app/mods/session-health (if herdr is installed)
# Safe to re-run. --force replaces a status line that isn't ours.
# Environment: PYTHON (default: python3 on PATH), SESSION_HEALTH_HOME (data folder).
set -eu

HERE="$(cd "$(dirname "$0")" && pwd)"
LAUNCHER="$HERE/session-health"
PY="${PYTHON:-$(command -v python3 || true)}"
SETTINGS="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json"
DATA="${SESSION_HEALTH_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/session-health}"
HERDR_HOME="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
FORCE="${1:-}"

[ -n "$PY" ] && [ -x "$PY" ] || { echo "python3 not found (set PYTHON=/path/to/python3)"; exit 1; }
"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "need Python 3.9+ ($PY)"; exit 1; }
chmod +x "$LAUNCHER"

# 1. Claude Code status line ---------------------------------------------------
mkdir -p "$DATA/backups" "$(dirname "$SETTINGS")"
BACKUP=""
if [ -f "$SETTINGS" ]; then
  BACKUP="$DATA/backups/settings.json.$(date +%Y%m%d-%H%M%S)"
  cp -p "$SETTINGS" "$BACKUP"
  echo "backup: $BACKUP"
fi

"$PY" - "$SETTINGS" "$PY" "$LAUNCHER" "$FORCE" <<'EOF'
import json, os, sys
path, python, launcher, force = sys.argv[1:5]
cfg = {}
if os.path.exists(path):
    with open(path, encoding="utf-8") as f:
        cfg = json.load(f)
have = cfg.get("statusLine")
ours = lambda v: "session_health" in json.dumps(v) or "session-health" in json.dumps(v)
if have and not ours(have) and force != "--force":
    sys.exit("settings.json already has a different statusLine:\n  %s\n"
             "re-run with --force to replace it" % json.dumps(have))
cfg["statusLine"] = {"type": "command",
                     "command": "%s -I -S %s statusline" % (python, launcher),
                     "padding": 0, "refreshInterval": 30}
tmp = path + ".session-health.tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2, ensure_ascii=False)
    f.write("\n")
os.replace(tmp, path)
print("statusLine registered in", path)
EOF
[ -n "$BACKUP" ] && { echo "--- diff (backup -> new) ---"; diff -u "$BACKUP" "$SETTINGS" || true; }

# 2. herdr panel ----------------------------------------------------------------
if [ -d "$HERDR_HOME" ]; then
  MOD="$HERDR_HOME/mods/session-health"
  mkdir -p "$MOD"
  cp "$HERE/integrations/herdr/session-health/main.js" "$HERE/integrations/herdr/session-health/mod.json" "$MOD/"
  "$PY" - "$MOD/config.js" "$PY" "$LAUNCHER" <<'EOF'
import json, sys
out, python, launcher = sys.argv[1:4]
with open(out, "w", encoding="utf-8") as f:
    f.write("// Written by install.sh.\nexport const LAUNCHER = %s;\nexport const DEMO = false;\n"
            % json.dumps([python, "-I", "-S", launcher]))
EOF
  echo "herdr panel installed: $MOD"
  if command -v herdr-app >/dev/null 2>&1; then herdr-app check "$MOD"; fi
else
  echo "herdr not found ($HERDR_HOME missing): skipped the panel"
fi

echo "done. Running Claude Code sessions pick up the status line within seconds."
