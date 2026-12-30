<?php
/* Service MiniPavi « LECAM test » : relie le Minitel au serveur de dialogue avec le
 * lecteur de cartes (serveur.py), puis revient à l'accueil.
 * Si le modem retournable est installé, une page conseille d'abord de passer par lui.
 * Même adresse que le service : MiniPavi ne demande pas de clé. */

const SERVEUR = '127.0.0.1:8191';
const RETOUR  = 'http://127.0.0.1/MiniPaviAcc/';
const MODEM   = '/opt/minitel-magis-lecam/modem/modem.py';

$demande = json_decode(file_get_contents('php://input'));
$pavi = $demande->PAVI ?? null;
if (!$pavi) {
    http_response_code(400);
    header('Content-Type: text/plain; charset=utf-8');
    exit("Service Minitel : a appeler par MiniPavi.\n");
}

// Contexte jamais vide : MiniPavi garderait l'ancien.
function repond($contenu, $direct = 'no', $suite = '', $commande = null, $contexte = '-') {
    $moi = 'http://' . $_SERVER['HTTP_HOST'] . strtok($_SERVER['REQUEST_URI'], '?');
    $r = ['version' => '1.1', 'content' => base64_encode($contenu), 'context' => $contexte,
          'echo' => 'off', 'directcall' => $direct, 'next' => $suite ?: $moi];
    if ($commande) $r['COMMAND'] = $commande;
    header('Content-Type: application/json');
    echo json_encode($r), "\n";
    exit;
}

// Texte d'une rangée. Vidéotex : 19 4x puis la lettre pour un accent.
function ligne($rangee, $texte, $colonne = 1) {
    $t = strtr($texte, ['é' => "\x19\x42e", 'è' => "\x19\x41e", 'à' => "\x19\x41a", 'ê' => "\x19\x43e"]);
    return "\x1F" . chr(64 + $rangee) . chr(64 + $colonne) . $t;
}

function page_choix() {
    $bande = fn($couleur, $t) => "\x1B\x5D\x1B$couleur" . $t . "\x18";        // vidéo inverse
    return "\x0C\x14" . ligne(3, "\x1B\x4FLECAM") . ligne(3, 'Lire et modifier les', 16) . ligne(4, 'répertoires de votre', 16)
        . ligne(5, 'carte Magis', 16)
        . ligne(7, $bande("\x47", ' RAPIDE : PAR TELEPHONE, TOUCHE 1'))
        . ligne(9, 'Le modem du Minitel se retourne et')
        . ligne(10, "le lecteur répond à 1200 bauds,")
        . ligne(11, "jusqu'à 10 fois plus vite.")
        . ligne(12, '1. Raccrochez.')
        . ligne(13, '2. Rappelez cette passerelle depuis un')
        . ligne(14, '   téléphone à touches.')
        . ligne(15, "3. Tapez 1 pendant l'annonce.")
        . ligne(16, '4. A la tonalité : Connexion/Fin.')
        . ligne(18, $bande("\x46", ' LENT : PAR CETTE PAGE'))
        . ligne(20, 'Sans retournement, à 75 bauds.')
        . ligne(21, 'Comptez deux à cinq minutes.')
        . ligne(23, "\x1B\x5D Suite \x1B\x5C continuer en lent")
        . ligne(24, "\x1B\x5D Sommaire \x1B\x5C accueil");
}

$fctn = $pavi->fctn ?? '';
if ($fctn === 'FIN') exit;
if ($fctn === 'DIRECTCALLENDED') repond('', 'yes-cnx', RETOUR);
if ($fctn === 'DIRECTCALLFAILED') {
    repond("\x0C\x1FJEServeur LECAM absent.\x1FLETapez Envoi pour revenir.", 'no', '', null, 'panne');
}
if (($pavi->context ?? '') === 'panne' && !in_array($fctn, ['CNX', 'DIRECTCNX', 'DIRECT'])) {
    repond('', 'yes-cnx', RETOUR);
}
if (is_file(MODEM)) {
    $choix = ($pavi->context ?? '') === 'choix' && !in_array($fctn, ['CNX', 'DIRECTCNX', 'DIRECT']);
    if ($choix && $fctn === 'SOMMAIRE') repond('', 'yes-cnx', RETOUR);
    if (!$choix || $fctn === 'REPETITION') repond(page_choix(), 'no', '', null, 'choix');
    if ($fctn !== 'SUITE') repond('', 'no', '', null, 'choix');
}
repond('', 'no', '', ['name' => 'connectToWs', 'param' => [
    'host' => SERVEUR, 'path' => '/', 'key' => '', 'echo' => 'off', 'case' => 'lower', 'proto' => '']]);
