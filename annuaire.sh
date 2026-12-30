#!/bin/sh
# Ajoute le code LECAM à l'annuaire de MiniPaviAcc, ou met à jour sa description, après confirmation.
#   sudo sh annuaire.sh [paviacc.conf]
set -e
CONF=${1:-/etc/minipavi/paviacc.conf}
# L'annuaire l'affiche sur deux lignes de 40 : « carte » commence la seconde.
INFOS="Lire et modifier le répertoire de votre carte à puce, avec le lecteur du Magis"
arret() { echo "ARRET : $1 (annuaire inchangé)" >&2; exit 1; }
[ -r "$CONF" ] || arret "$CONF illisible, lancer avec sudo"
# Une ligne par service : code|url|description
liste() { php -r '$x = simplexml_load_file($argv[1]); if (!$x || $x->getName() != "config") exit(1);
  foreach ($x->annuaire as $a) foreach ($a->service as $s)
    echo strtoupper(trim($s["code"])), "|", $s->url, "|", preg_replace("/\s+/", " ", trim($s->infos)), "\n";' "$1"; }
AVANT=$(liste "$CONF") || arret "XML non reconnu"
NEUF=$(mktemp)
trap 'rm -f "$NEUF"' EXIT
case $(echo "$AVANT" | grep -c '^LECAM|' || true) in
0)
  [ "$(grep -c '</annuaire>' "$CONF")" = 1 ] || arret "il faut une seule ligne </annuaire>"
  INFOS=$INFOS awk '/<\/annuaire>/ { i = index($0, "</annuaire>"); if (substr($0, 1, i - 1) ~ /[^ \t]/) { print substr($0, 1, i - 1); $0 = substr($0, i) }
    print "\t\t<service code=\"LECAM\">"
    print "\t\t\t<url>http://127.0.0.1/lecam/</url>"
    print "\t\t\t<infos>" ENVIRON["INFOS"] "</infos>"
    print "\t\t</service>" } { print }' "$CONF" > "$NEUF"
  VOULU="$AVANT
LECAM|http://127.0.0.1/lecam/|$INFOS"
  FAIT="LECAM ajouté"; SAUVE=$CONF.bak-avant-lecam ;;
1)
  if echo "$AVANT" | grep -qxF "LECAM|http://127.0.0.1/lecam/|$INFOS"; then echo "ok  LECAM est déjà dans l'annuaire, à jour"; exit 0; fi
  # Seule la description change, dans le seul bloc LECAM.
  php -r '$n = 0; $s = preg_replace_callback("~<service\b[^>]*\bcode\s*=\s*([\"\x27])\s*lecam\s*\\1[^>]*>.*?</service>~is", function ($m) use ($argv) {
      $i = "<infos>" . $argv[2] . "</infos>";
      $b = preg_replace_callback("~<infos>.*?</infos>|<infos\s*/>~is", fn($x) => $i, $m[0], 1, $k);
      return $k ? $b : preg_replace_callback("~[ \t]*</service>$~i", fn($x) => "\t\t\t$i\n\t\t</service>", $m[0]);
    }, file_get_contents($argv[1]), -1, $n);
    if ($s === null || $n != 1) exit(1); echo $s;' "$CONF" "$INFOS" > "$NEUF" || arret "service LECAM non reconnu"
  VOULU=$(echo "$AVANT" | INFOS=$INFOS awk -F'|' '/^LECAM\|/ { print $1 "|" $2 "|" ENVIRON["INFOS"]; next } { print }')
  if cmp -s "$CONF" "$NEUF"; then echo "ok  description de LECAM déjà à jour"; exit 0; fi
  FAIT="description de LECAM mise à jour"; SAUVE=$CONF.bak-description-lecam ;;
*) arret "LECAM y figure plusieurs fois" ;;
esac
APRES=$(liste "$NEUF") || arret "résultat invalide"
[ "$APRES" = "$VOULU" ] || arret "résultat inattendu"
echo "Modification de $CONF :"
diff -u "$CONF" "$NEUF" || true
printf "L'appliquer ? [o/N] "
read -r rep || rep=
case "$rep" in o|O|oui) ;; *) echo "Annuaire inchangé."; exit 0 ;; esac
cp -p "$CONF" "$SAUVE"
cat "$NEUF" > "$CONF"            # garde le propriétaire et les droits
echo "ok  $FAIT (sauvegarde : $SAUVE)"
