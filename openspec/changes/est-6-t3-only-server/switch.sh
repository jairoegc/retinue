#!/usr/bin/env bash
# EST-6 4.1: the operator moves the running system to the front-end, or back.
#   bash switch.sh on | off
# Run from a terminal outside any session: it stops the server sessions run in.
set -euo pipefail

VERSION=0.1.9
REPO="$(cd "$(dirname "$0")/../../.." && pwd)"
INSTANCE="$(readlink -f "$HOME/.config/retinue/instance")"
ENGINE="$HOME/.local/opt/retinue/engine/current"
UNITS="$HOME/.config/systemd/user"
SERVER=retinue-opencode.service
HEALTH=retinue-opencode-health.timer

# Set or unset opencode.managed_by, then refresh what the gate reads.
managed() {
  python3 - "$INSTANCE/instance.json" "$1" <<'E'
import json, pathlib, sys
path, state = pathlib.Path(sys.argv[1]), sys.argv[2]
data = json.loads(path.read_text())
block = data.setdefault("opencode", {})
if state == "on":
    block["managed_by"] = "front-end"
else:
    block.pop("managed_by", None)
path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
E
  python3 "$ENGINE/bin/gate_policy.py" write
}

mail_units() {
  PYTHONPATH="$ENGINE/bin" python3 - "$ENGINE" "$UNITS" <<'E'
import pathlib, sys
import instance, mail_deliver, mailbox
engine, folder = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
prefix = instance.current().unit_prefix()
found = mail_deliver.units(engine / "bin/mail_deliver.py", prefix, mailbox.MAILBOX_FILE)
for name, text in found.items():
    (folder / name).write_text(text)
print(prefix)
E
}

on() {
  command -v t3 >/dev/null || { echo "t3 is not on PATH"; exit 1; }
  systemctl --user list-units >/dev/null
  # The wrapper and the delivery both refuse an instance that does not load.
  PYTHONPATH="$REPO/bin" python3 -c 'import instance; instance.current()'

  echo "== 1. install and adopt $VERSION"
  python3 "$REPO/bin/adopt.py" engine "$VERSION"

  echo "== 2. pin the front-end"
  mkdir -p "$INSTANCE/services/t3code"
  t3 --version > "$INSTANCE/services/t3code/version"

  echo "== 3. delivery units"
  prefix="$(mail_units)"
  systemctl --user daemon-reload

  trap 'echo "FAILED after the server was stopped. Go back: bash $0 off"' ERR

  echo "== 4. stop our server"
  systemctl --user disable --now "$HEALTH" "$SERVER"

  echo "== 5. move the account (sessions and logins) to the wrapper's"
  root="$(PYTHONPATH="$ENGINE/bin" python3 -c \
    'from headless_opencode import DEFAULT_ACCOUNTS_ROOT as r; print(r)')"
  from="$root/server-retinue/data"
  to="$root/front-retinue/data"
  [ -d "$from" ] || { echo "no server account at $from"; exit 1; }
  if [ -e "$to" ]; then mv "$to" "$to.before-switch-$(date +%s)"; fi
  mkdir -p "$(dirname "$to")"
  cp -a "$from" "$to"

  echo "== 6. switch on"
  managed on
  systemctl --user enable --now "$prefix-mail.timer" "$prefix-mail.path"

  cat <<E

Done. Now, in T3, on the OpenCode provider:
  - note the server URL (you need it to go back), then clear it and its password
  - binary path: $ENGINE/bin/front_opencode.py
Then restart T3 and write in any thread.
E
}

off() {
  prefix="$(mail_units)"
  systemctl --user disable --now "$prefix-mail.timer" "$prefix-mail.path" || true
  managed off
  systemctl --user enable --now "$SERVER" "$HEALTH"
  cat <<E

Server is back. In T3, on the OpenCode provider: restore the server URL and
password, clear the binary path, and restart T3. Sessions opened while
switched stay in the wrapper's account.
E
}

case "${1:-}" in
  on) on ;;
  off) off ;;
  *) echo "usage: switch.sh on|off"; exit 2 ;;
esac
