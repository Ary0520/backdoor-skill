#!/usr/bin/env bash
# Timers on this computer, for this user. on | on --search | off | status
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
units="$HOME/.config/systemd/user"
root="${here%/.claude/skills/backdoor/engine}"          # the home folder or the repo: wherever /backdoor is found
write() { mkdir -p "$units"; printf '%s\n' "$2" > "$units/$1"; }
case "${1:-status}" in
  on)
    [ -f "${BACKDOOR_HOME:-$HOME/backdoor}/mail.json" ] || { echo "Set up personal Gmail first: python3 $here/mailer.py setup"; exit 1; }
    write backdoor-mail.service "[Unit]
Description=Backdoor: check replies, send approved follow-ups
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 $here/mailer.py tick"
    write backdoor-mail.timer "[Unit]
Description=Backdoor mail, every 30 minutes in the day
[Timer]
OnCalendar=*-*-* 08..21:07,37:00
Persistent=true
[Install]
WantedBy=timers.target"
    list="backdoor-mail.timer"
    if [ "${2:-}" = "--search" ]; then
      write backdoor-search.service "[Unit]
Description=Backdoor: morning search, leaves drafts waiting
[Service]
Type=oneshot
WorkingDirectory=$root
TimeoutStartSec=3600
ExecStart=$(command -v claude) -p --strict-mcp-config \"/backdoor morning\""
      write backdoor-search.timer "[Unit]
Description=Backdoor search, weekday mornings
[Timer]
OnCalendar=Mon..Fri 08:30
Persistent=true
[Install]
WantedBy=timers.target"
      list="$list backdoor-search.timer"
    fi
    systemctl --user daemon-reload
    systemctl --user enable --now $list
    ;;
  off)
    systemctl --user disable --now backdoor-mail.timer backdoor-search.timer 2>/dev/null || true
    rm -f "$units"/backdoor-{mail,search}.{service,timer}
    systemctl --user daemon-reload
    echo "Autopilot is off."
    ;;
  status) systemctl --user list-timers 'backdoor-*' --all --no-pager ;;
  *) echo "on | on --search | off | status"; exit 2 ;;
esac
