#!/bin/bash
# Run the agent, the iMessage bridge and its tunnel as macOS background services.
# They start at login and restart when they stop.
#   scripts/imessage-services.sh install | uninstall | status
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
LOGS="$HOME/Library/Logs/charm"
DOMAIN="gui/$(id -u)"
NAMES=(agent imessage tunnel)
# Its own port, so `npm run dev` can still start an agent on 8123.
AGENT_PORT=8125

tool() { command -v "$1" || { echo "missing: $1" >&2; exit 1; }; }

plist() { # name, working directory, program arguments...
  local name="$1" dir="$2"
  shift 2
  {
    cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.charm.$name</string>
  <key>WorkingDirectory</key><string>$dir</string>
  <key>ProgramArguments</key><array>
EOF
    for arg in "$@"; do echo "    <string>$arg</string>"; done
    cat <<EOF
  </array>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$TOOLS:/usr/bin:/bin</string>
    <key>PYTHONUNBUFFERED</key><string>1</string>
    <key>CHARM_AGENT_PORT</key><string>$AGENT_PORT</string>
    <key>CHARM_AGENT_URL</key><string>http://127.0.0.1:$AGENT_PORT</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>$LOGS/$name.log</string>
  <key>StandardErrorPath</key><string>$LOGS/$name.log</string>
</dict></plist>
EOF
  } >"$AGENTS/com.charm.$name.plist"
}

uninstall() {
  for name in "${NAMES[@]}"; do
    launchctl bootout "$DOMAIN/com.charm.$name" 2>/dev/null || true
    # Removal finishes after the command returns. Installing before then fails.
    while launchctl print "$DOMAIN/com.charm.$name" >/dev/null 2>&1; do sleep 1; done
    rm -f "$AGENTS/com.charm.$name.plist"
  done
}

case "${1:-}" in
  install)
    # launchd finds the program on its own short PATH, so name each one in full.
    UV="$(tool uv)" PYTHON="$(tool python3)"
    TOOLS="$(dirname "$UV"):$(dirname "$PYTHON"):$(dirname "$(tool cloudflared)")"
    mkdir -p "$AGENTS" "$LOGS"
    uninstall
    plist agent "$ROOT" "$UV" run --directory agent python -m charm_agent
    plist imessage "$ROOT/agent" "$PYTHON" -m charm_imessage
    plist tunnel "$ROOT" "$PYTHON" scripts/imessage_tunnel.py
    for name in "${NAMES[@]}"; do launchctl bootstrap "$DOMAIN" "$AGENTS/com.charm.$name.plist"; done
    echo "installed. logs: $LOGS"
    ;;
  uninstall)
    uninstall
    echo "removed"
    ;;
  status)
    for name in "${NAMES[@]}"; do
      state="$(launchctl print "$DOMAIN/com.charm.$name" 2>/dev/null | awk '/^\tstate =/ {print $3}' || true)"
      echo "$name: ${state:-not installed}"
    done
    ;;
  *)
    echo "usage: $0 install | uninstall | status" >&2
    exit 2
    ;;
esac
