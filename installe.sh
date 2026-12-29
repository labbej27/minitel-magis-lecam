#!/bin/sh
# Sur le serveur MiniPavi : sudo sh installe.sh [dossier web]
# Ajoute DOSSIER_WEB/lecam/index.php puis, après confirmation, le code LECAM à l'annuaire.
set -e
cd "$(dirname "$0")"
WEB=${1:-/var/www/minitel}
arret() { echo "ARRET : $1" >&2; exit 1; }
[ "$(id -u)" = 0 ] || arret "à lancer avec sudo"
[ -d "$WEB" ] || arret "dossier web $WEB introuvable, le donner en argument"
if [ -e "$WEB/lecam" ] && ! grep -qs "LECAM test" "$WEB/lecam/index.php"; then
  arret "$WEB/lecam existe déjà et n'est pas ce service"
fi
mkdir -p "$WEB/lecam"
install -m 644 index.php "$WEB/lecam/index.php"
curl -s -m 5 -d '{"PAVI":{"fctn":"CNX"}}' http://127.0.0.1/lecam/ | grep -q connectToWs \
  || arret "http://127.0.0.1/lecam/ ne répond pas comme prévu"
echo "ok  service http://127.0.0.1/lecam/"
sh annuaire.sh
