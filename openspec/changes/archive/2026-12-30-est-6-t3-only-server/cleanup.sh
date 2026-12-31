#!/usr/bin/env bash
# EST-6 4.3: remove what our own OpenCode server left on this machine.
#   bash cleanup.sh
# Run once, by the operator, from a terminal outside any session. Safe to
# repeat. The old server account folder stays; only its password file goes.
set -euo pipefail

UNITS="$HOME/.config/systemd/user"
OLD="retinue-opencode-health.timer retinue-opencode-health.service retinue-opencode.service"
PASSWORD_FILE="$HOME/.local/share/retinue/opencode/server-retinue/server.env"

systemctl --user list-units >/dev/null

for unit in $OLD; do
  if [ -e "$UNITS/$unit" ]; then
    systemctl --user disable --now "$unit" || true
    rm -f "$UNITS/$unit"
    echo "removed $unit"
  fi
done
systemctl --user daemon-reload
# A unit that once failed stays listed until reset.
systemctl --user reset-failed 'retinue-opencode*' 2>/dev/null || true

if [ -e "$PASSWORD_FILE" ]; then
  rm -f "$PASSWORD_FILE"
  echo "removed the server password file"
fi

echo "Done. The spend and mail units are still in place."
