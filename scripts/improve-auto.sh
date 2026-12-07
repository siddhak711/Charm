#!/bin/bash
# Run the self-improvement loop on its own, every 3 hours, within a daily spending cap.
#   scripts/improve-auto.sh install [daily-cap-dollars]   start (default cap: 10)
#   scripts/improve-auto.sh uninstall                     stop
#   scripts/improve-auto.sh status                        is it on, today's spend, last log lines
set -euo pipefail

LABEL="com.charm.improve-auto"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
LOG="$HOME/.charm/improve/auto.log"
UV="$(command -v uv || true)"

case "${1:-status}" in
  install)
    CAP="${2:-10}"
    [ -n "$UV" ] || { echo "uv not found on PATH"; exit 1; }
    mkdir -p "$(dirname "$PLIST")" "$(dirname "$LOG")"
    cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$UV</string><string>run</string><string>--directory</string><string>$REPO/agent</string>
    <string>python</string><string>-m</string><string>charm_improve</string><string>auto</string>
    <string>--daily-cap</string><string>$CAP</string>
  </array>
  <key>StartInterval</key><integer>10800</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
</dict>
</plist>
PLIST
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    launchctl bootstrap "gui/$(id -u)" "$PLIST"
    echo "On: the loop runs every 3 hours, at most \$$CAP a day. Log: $LOG"
    ;;
  uninstall)
    launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
    [ -f "$PLIST" ] && mv "$PLIST" "$PLIST.off"
    echo "Off: the loop no longer runs on its own."
    ;;
  status)
    if launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1; then echo "On"; else echo "Off"; fi
    SPEND="$HOME/.charm/improve/spend.json"
    [ -f "$SPEND" ] && echo "Spent today: \$$(python3 -c "import json,datetime;print(json.load(open('$SPEND')).get(datetime.date.today().isoformat(),0))")"
    [ -f "$LOG" ] && tail -5 "$LOG"
    ;;
  *) echo "usage: $0 install [cap] | uninstall | status"; exit 1 ;;
esac
