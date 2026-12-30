#!/bin/sh
# Installe le modem retournable et le menu vocal, sur le serveur MiniPavi où tourne aussi Asterisk :
#
#   sudo sh modem/installe.sh [extensions.conf]
#
# À lancer après ../installe.sh. On peut le relancer pour mettre à jour. modem/retire.sh fait l'inverse.
set -e
cd "$(dirname "$0")"
EXT=${1:-/etc/asterisk/extensions.conf}
PROG=/opt/minitel-magis-lecam/modem
UNITE=minitel-lecam-modem.service
APPEL='exten => s,n,Gosub(menu-lecam,s,1)'
INCLUT='#include extensions_lecam.conf'
MENU=$(dirname "$EXT")/extensions_lecam.conf
arret() { echo "ARRET : $1" >&2; exit 1; }
ast() { asterisk -rx "$1"; }

# --- Vérifications, avant de toucher à quoi que ce soit
[ "$(id -u)" = 0 ] || arret "à lancer avec sudo"
for c in gcc asterisk python3 ss awk; do command -v $c >/dev/null || arret "$c manque"; done
systemctl -q is-active minitel-lecam.service || arret "le service LECAM ne tourne pas : lancer d'abord sudo sh installe.sh"
[ -w "$EXT" ] || arret "$EXT introuvable, le donner en argument"
ast "core show uptime" >/dev/null 2>&1 || arret "Asterisk ne répond pas"
for a in Read AudioSocket TryExec Playback Gosub; do
  ast "core show application $a" | grep -qi "synopsis" || arret "Asterisk n'a pas l'application $a"
done
ast "module show like format_wav.so" | grep -q Running || arret "Asterisk n'a pas format_wav"
if ! systemctl -q is-active $UNITE && ss -Hltn 'sport = :8192' | grep -q .; then arret "le port 8192 est déjà pris"; fi
if [ -e "$MENU" ] && ! grep -q '^\[menu-lecam\]' "$MENU"; then arret "$MENU existe déjà et n'est pas ce menu"; fi

# --- Préparation du plan de numérotation : l'appel du menu se place au début du traitement de [minipavi],
#     avant les réglages de volume, qui ne concernent que le modem de MiniPavi.
NEUF=$(mktemp); TMP=$(mktemp -d)
trap 'rm -rf "$NEUF" "$TMP"' EXIT
awk -v appel="$APPEL" -v inclut="$INCLUT" '
  /^[ \t]*\[/ { dedans = ($0 ~ /^[ \t]*\[minipavi\]/) }
  index($0, appel) == 1 { deja = 1 }
  index($0, inclut) == 1 { inclus = 1 }
  dedans && !deja && !mis && /^[ \t]*exten[ \t]*=>[ \t]*s,n,(Set\(VOLUME|Answer)/ { print appel; mis = 1 }
  { print }
  END { if (!inclus) print "\n" inclut; exit !(deja || mis) }' "$EXT" > "$NEUF" \
  || arret "contexte [minipavi] non reconnu dans $EXT (rien n'a été changé)"

# --- Modem
gcc -O2 -shared -fPIC -o "$TMP/libv23.so" v23.c -lm || arret "la compilation a échoué"
install -d -m 755 $PROG $PROG/voix
install -m 644 modem.py pont.py pce.py liaison.py v23.py v23.c $PROG/
install -m 755 "$TMP/libv23.so" $PROG/
install -m 644 voix/*.wav $PROG/voix/
install -m 644 $UNITE /etc/systemd/system/$UNITE
systemctl daemon-reload
systemctl -q enable $UNITE
systemctl restart $UNITE
n=0
until ss -Hltn 'sport = :8192' | grep -q .; do
  n=$((n + 1)); [ $n -lt 10 ] || { journalctl -u $UNITE -n 15 --no-pager >&2; arret "le modem ne démarre pas"; }
  sleep 1
done
echo "ok  modem sur 127.0.0.1:8192, démarré avec la machine"

# --- Menu vocal
install -m 644 extensions_lecam.conf "$MENU"
if cmp -s "$EXT" "$NEUF"; then
  ast "dialplan reload" >/dev/null
  echo "ok  menu vocal à jour"
else
  echo "Modification de $EXT :"
  diff -u "$EXT" "$NEUF" || true
  printf "L'appliquer ? Tous les appels entrants passeront par le menu vocal. [o/N] "
  read -r rep || rep=
  case "$rep" in o|O|oui) ;; *) echo "Plan de numérotation inchangé : le menu n'est pas actif."; exit 0 ;; esac
  SAUVE=$EXT.avant-lecam-$(date +%Y%m%d-%H%M%S)
  cp -p "$EXT" "$SAUVE"
  cat "$NEUF" > "$EXT"           # garde le propriétaire et les droits
  ast "dialplan reload" >/dev/null || true
  sleep 1
  if ! ast "dialplan show minipavi" | grep -q "Gosub(menu-lecam" || ! ast "dialplan show menu-lecam" | grep -q AudioSocket; then
    cat "$SAUVE" > "$EXT"; ast "dialplan reload" >/dev/null || true
    arret "Asterisk n'a pas pris le menu : ancien plan remis"
  fi
  echo "ok  menu vocal actif (sauvegarde : $SAUVE)"
fi
echo
echo "Journal du modem : journalctl -u minitel-lecam-modem -f"
