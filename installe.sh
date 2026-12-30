#!/bin/sh
# Installation complète, à lancer sur le serveur MiniPavi :
#
#   sudo sh installe.sh [dossier web] [paviacc.conf]
#
# 1. le serveur de dialogue, dans /opt/minitel-magis-lecam, démarré avec la machine ;
# 2. la page du service, dans DOSSIER_WEB/lecam ;
# 3. le code LECAM et sa description dans l'annuaire de MiniPaviAcc, après confirmation.
# On peut le relancer pour mettre à jour. retire.sh fait l'inverse.
set -e
cd "$(dirname "$0")"
WEB=${1:-/var/www/minitel}
CONF=${2:-/etc/minipavi/paviacc.conf}
PROG=/opt/minitel-magis-lecam
DONNEES=/var/lib/minitel-lecam
UNITE=minitel-lecam.service
arret() { echo "ARRET : $1" >&2; exit 1; }

# --- Vérifications, avant de toucher à quoi que ce soit
[ "$(id -u)" = 0 ] || arret "à lancer avec sudo"
[ -d /run/systemd/system ] || arret "systemd est nécessaire"
for c in python3 php curl ss useradd; do command -v $c >/dev/null || arret "$c manque"; done
[ -x /usr/bin/python3 ] || arret "/usr/bin/python3 manque"
/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || arret "Python 3.9 ou plus récent est nécessaire"
[ -d "$WEB" ] || arret "dossier web $WEB introuvable, le donner en argument"
[ -r "$CONF" ] || arret "$CONF introuvable, le donner en second argument"
if [ -e "$WEB/lecam" ] && ! grep -qs "LECAM test" "$WEB/lecam/index.php"; then
  arret "$WEB/lecam existe déjà et n'est pas ce service"
fi
if [ -e "$PROG" ] && [ ! -e "$PROG/lecam.py" ]; then arret "$PROG existe déjà et n'est pas ce service"; fi
if ! systemctl -q is-active $UNITE && ss -Hltn 'sport = :8191' | grep -q .; then
  ss -Hltnp 'sport = :8191' >&2
  arret "le port 8191 est déjà pris. Si c'est l'ancien tunnel SSH, fermez-le, puis relancez ce script"
fi

# --- Serveur de dialogue
id minitel-lecam >/dev/null 2>&1 || useradd --system --home-dir $DONNEES --no-create-home --shell /usr/sbin/nologin minitel-lecam
install -d -m 755 $PROG
install -m 644 lecam.py carte.py editeur.py serveur.py LICENSE $PROG/
install -d -m 700 -o minitel-lecam -g minitel-lecam $DONNEES $DONNEES/copies
# Copies de cartes fournies à côté du script : elles servent au choix 4. Aucune n'est écrasée.
for f in copies/*.bin; do
  if [ -f "$f" ] && [ ! -e "$DONNEES/$f" ]; then
    install -m 600 -o minitel-lecam -g minitel-lecam "$f" "$DONNEES/$f"; echo "ok  reprise de $f"
  fi
done
install -m 644 $UNITE /etc/systemd/system/$UNITE
systemctl daemon-reload
systemctl -q enable $UNITE
systemctl restart $UNITE
essai_ws() {
  curl -s -i -N -m 1 -H 'Connection: Upgrade' -H 'Upgrade: websocket' -H 'Sec-WebSocket-Version: 13' \
    -H 'Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==' http://127.0.0.1:8191/ 2>/dev/null | grep -aq 's3pPLMBiTxaQ9kYGzzhZRbK+xOo='
}
n=0
until essai_ws; do
  n=$((n + 1))
  [ $n -lt 10 ] || { journalctl -u $UNITE -n 15 --no-pager >&2; arret "le serveur de dialogue ne répond pas"; }
  sleep 1
done
echo "ok  serveur de dialogue sur 127.0.0.1:8191, démarré avec la machine"

# --- Page du service
mkdir -p "$WEB/lecam"
install -m 644 index.php "$WEB/lecam/index.php"
curl -s -m 5 -d '{"PAVI":{"fctn":"SUITE","context":"choix"}}' http://127.0.0.1/lecam/ | grep -q connectToWs \
  || arret "http://127.0.0.1/lecam/ ne répond pas comme prévu : $WEB est-il bien la racine web ?"
echo "ok  service http://127.0.0.1/lecam/"

# --- Annuaire
sh annuaire.sh "$CONF"
echo
echo "Journal : $DONNEES/journal.log    État : systemctl status minitel-lecam"
