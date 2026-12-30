#!/bin/sh
# Retire le service : sudo sh retire.sh [dossier web] [paviacc.conf]
# Le journal et les copies de cartes sont gardés.
set -e
WEB=${1:-/var/www/minitel}
CONF=${2:-/etc/minipavi/paviacc.conf}
[ -w "$CONF" ] || { echo "ARRET : $CONF non modifiable, lancer avec sudo" >&2; exit 1; }
NEUF=$(mktemp); trap 'rm -f "$NEUF"' EXIT
awk '/<service code="LECAM">/ { saute = 1 } !saute { print } /<\/service>/ { saute = 0 }' "$CONF" > "$NEUF"
php -r 'exit(@simplexml_load_file($argv[1]) ? 0 : 1);' "$NEUF" || { echo "ARRET : résultat invalide, rien changé" >&2; exit 1; }
cat "$NEUF" > "$CONF"
if grep -qs "LECAM test" "$WEB/lecam/index.php"; then rm "$WEB/lecam/index.php"; rmdir "$WEB/lecam"; fi
if [ -e /etc/systemd/system/minitel-lecam.service ]; then
  systemctl -q disable --now minitel-lecam.service
  rm /etc/systemd/system/minitel-lecam.service
  systemctl daemon-reload
fi
if [ -e /opt/minitel-magis-lecam/lecam.py ]; then
  for f in lecam.py carte.py editeur.py serveur.py LICENSE; do rm -f "/opt/minitel-magis-lecam/$f"; done
  rmdir /opt/minitel-magis-lecam 2>/dev/null || echo "    reste le modem : sudo sh modem/retire.sh"
fi
echo "ok  LECAM retiré"
[ ! -d /var/lib/minitel-lecam ] || echo "    journal et copies de cartes gardés dans /var/lib/minitel-lecam"
