<?php
/* Service MiniPavi « LECAM test » : relie le Minitel au serveur de dialogue avec le
 * lecteur de cartes (serveur.py), puis revient à l'accueil.
 * Même adresse que le service : MiniPavi ne demande pas de clé. */

const SERVEUR = '127.0.0.1:8191';
const RETOUR  = 'http://127.0.0.1/MiniPaviAcc/';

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

$fctn = $pavi->fctn ?? '';
if ($fctn === 'FIN') exit;
if ($fctn === 'DIRECTCALLENDED') repond('', 'yes-cnx', RETOUR);
if ($fctn === 'DIRECTCALLFAILED') {
    repond("\x0C\x1FJEServeur LECAM absent.\x1FLETapez Envoi pour revenir.", 'no', '', null, 'panne');
}
if (($pavi->context ?? '') === 'panne' && !in_array($fctn, ['CNX', 'DIRECTCNX', 'DIRECT'])) {
    repond('', 'yes-cnx', RETOUR);
}
repond('', 'no', '', ['name' => 'connectToWs', 'param' => [
    'host' => SERVEUR, 'path' => '/', 'key' => '', 'echo' => 'off', 'case' => 'lower', 'proto' => '']]);
