#!/bin/sh
# Remove agent-session-health: our statusLine entry (only if it is ours), the herdr
# panel, and with --purge the session records (settings backups are kept).
set -eu

SETTINGS="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json"
DATA="${SESSION_HEALTH_HOME:-${XDG_DATA_HOME:-$HOME/.local/share}/session-health}"
HERDR_HOME="${HERDR_APP_HOME:-$HOME/.config/herdr-app}"
PY="${PYTHON:-$(command -v python3)}"

if [ -f "$SETTINGS" ]; then
  mkdir -p "$DATA/backups"
  BACKUP="$DATA/backups/settings.json.$(date +%Y%m%d-%H%M%S)"
  cp -p "$SETTINGS" "$BACKUP"
  "$PY" - "$SETTINGS" <<'EOF'
import json, os, sys
path = sys.argv[1]
with open(path, encoding="utf-8") as f:
    cfg = json.load(f)
line = json.dumps(cfg.get("statusLine", ""))
if "session_health" in line or "session-health" in line:
    del cfg["statusLine"]
    tmp = path + ".session-health.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, path)
    print("statusLine removed from", path)
else:
    print("statusLine is not session-health's; left alone")
EOF
  diff -u "$BACKUP" "$SETTINGS" || true
fi

if [ -d "$HERDR_HOME/mods/session-health" ]; then
  rm -rf "$HERDR_HOME/mods/session-health" && echo "herdr panel removed"
fi

if [ "${1:-}" = "--purge" ]; then
  rm -rf "$DATA/sessions" "$DATA/terminals" && echo "session records removed (backups kept in $DATA/backups)"
fi
