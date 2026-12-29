#!/bin/sh
# Ajoute le code LECAM à l'annuaire de MiniPaviAcc, après confirmation.
#   sudo sh annuaire.sh [paviacc.conf]
set -e
CONF=${1:-/etc/minipavi/paviacc.conf}
arret() { echo "ARRET : $1 (annuaire inchangé)" >&2; exit 1; }
[ -r "$CONF" ] || arret "$CONF illisible, lancer avec sudo"
liste() { php -r '$x = simplexml_load_file($argv[1]); if (!$x || $x->getName() != "config") exit(1);
  foreach ($x->annuaire as $a) foreach ($a->service as $s) echo strtoupper(trim($s["code"])), "|", $s->url, "\n";' "$1"; }
AVANT=$(liste "$CONF") || arret "XML non reconnu"
if echo "$AVANT" | grep -q '^LECAM|'; then echo "ok  LECAM est déjà dans l'annuaire"; exit 0; fi
[ "$(grep -c '</annuaire>' "$CONF")" = 1 ] || arret "il faut une seule ligne </annuaire>"
NEUF=$(mktemp)
trap 'rm -f "$NEUF"' EXIT
awk '/<\/annuaire>/ { i = index($0, "</annuaire>"); if (substr($0, 1, i - 1) ~ /[^ \t]/) { print substr($0, 1, i - 1); $0 = substr($0, i) }
  print "\t\t<service code=\"LECAM\">"
  print "\t\t\t<url>http://127.0.0.1/lecam/</url>"
  print "\t\t\t<infos>Repertoire des cartes Magis, par le lecteur du Minitel</infos>"
  print "\t\t</service>" } { print }' "$CONF" > "$NEUF"
APRES=$(liste "$NEUF") || arret "résultat invalide"
[ "$APRES" = "$AVANT
LECAM|http://127.0.0.1/lecam/" ] || arret "résultat inattendu"
echo "Modification de $CONF :"
diff -u "$CONF" "$NEUF" || true
printf "L'appliquer ? [o/N] "
read -r rep || rep=
case "$rep" in o|O|oui) ;; *) echo "Annuaire inchangé."; exit 0 ;; esac
cp -p "$CONF" "$CONF.bak-avant-lecam"
cat "$NEUF" > "$CONF"            # garde le propriétaire et les droits
echo "ok  LECAM ajouté (sauvegarde : $CONF.bak-avant-lecam)"
