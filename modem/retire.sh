#!/bin/sh
# Retire le menu vocal et le modem : sudo sh modem/retire.sh [extensions.conf]
# Le service LECAM reste accessible par MiniPavi.
set -e
EXT=${1:-/etc/asterisk/extensions.conf}
[ -w "$EXT" ] || { echo "ARRET : $EXT non modifiable, lancer avec sudo" >&2; exit 1; }
NEUF=$(mktemp); trap 'rm -f "$NEUF"' EXIT
grep -vxF -e 'exten => s,n,Gosub(menu-lecam,s,1)' -e '#include extensions_lecam.conf' "$EXT" > "$NEUF"
cat "$NEUF" > "$EXT"
rm -f "$(dirname "$EXT")/extensions_lecam.conf"
asterisk -rx "dialplan reload" >/dev/null || true
if [ -e /etc/systemd/system/minitel-lecam-modem.service ]; then
  systemctl -q disable --now minitel-lecam-modem.service
  rm /etc/systemd/system/minitel-lecam-modem.service
  systemctl daemon-reload
fi
[ ! -e /opt/minitel-magis-lecam/modem/pont.py ] || rm -r /opt/minitel-magis-lecam/modem
echo "ok  menu vocal et modem retirés"
