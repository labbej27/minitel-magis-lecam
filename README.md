# Minitel Magis : lire et écrire sa carte à puce par téléphone

Un service Minitel qui utilise le **lecteur de cartes intégré au Magis** pour afficher et modifier le répertoire d'une carte Magis. Pas de PC ni de lecteur de cartes à brancher : le serveur envoie au Minitel de petits programmes, et c'est le lecteur du Minitel qui les exécute.

C'est le mécanisme prévu à l'époque pour le LECAM, le lecteur de cartes de France Télécom.

**Première écriture réussie sur une vraie carte le 30 décembre 2026.**

![Menu du service : répertoire, second répertoire, essai du lecteur, annulation de la dernière écriture](docs/menu.png)

*Le menu du service, vu dans un émulateur Minitel. Depuis cette capture, le choix 2 permet aussi de modifier.*

> Pour les trames, les consignes et les codes des instructions, voir **[docs/LECAM.md](docs/LECAM.md)**.

Pour faire la même chose depuis un ordinateur avec un lecteur PC/SC, voir [minitel-magis-repertoire](https://github.com/labbej27/minitel-magis-repertoire).

## L'ancêtre : le 3614 MAGIS

Au dos de la carte Magis, France Télécom avait imprimé : « Pour modifier le répertoire de la carte, taper **3614 MAGIS** ». La carte Magis Club renvoyait au **3623 MAGIS**. Ce projet redonne au Magis cette fonction, avec ses propres programmes : je n'ai trouvé ni page ni description technique du service d'origine. Si vous en avez une trace, elle m'intéresse.

<img src="docs/cartes-magis.jpg" width="380" alt="Dos des cartes Magis et Magis Club, qui invitent à taper 3614 MAGIS et 3623 MAGIS pour modifier le répertoire">

*Photo : [Minitel Research Lab, USA](https://minitel.us/peripherals/3623-magis-club-access-control-card-blue), licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/deed.fr).*

## Où ça en est

| Fonction | Fausse carte | Vraie carte, sur un Magis |
|---|---|---|
| Lire le répertoire personnel (`6F11`) | oui | **oui** |
| Ajouter une fiche | oui | **oui** |
| Supprimer une fiche du répertoire personnel | oui | **oui** |
| Modifier une fiche du répertoire personnel | oui | **oui** |
| Annuler la dernière écriture | oui | pas encore essayé |
| Lire le second répertoire (`6F3A`) | oui | **oui** |
| Écrire dans le second répertoire | oui | **oui** |
| Magis Club, LECAM externe | non | pas encore essayé |

Une lecture de 10 fiches prend environ 2 min 30, un ajout 3 min 40 avec les vérifications : le Minitel n'émet qu'à 75 bauds.

Le lecteur sait aussi retourner le modem pour répondre à 1200 bauds. La passerelle MiniPavi ne le permet pas, mais le [modem retournable](docs/MODEM.md) de ce dépôt, si : mon Magis lit alors les 10 fiches en 15 s et fait un ajout vérifié en 37 s, une suppression en 32 s. Ces durées ont été relevées sur mon réseau local. La version du dépôt marche aussi par le réseau téléphonique, avec la correction d'erreurs du Minitel. Le service reconnaît tout seul une ligne rapide et demande alors plusieurs morceaux par réponse ; `--lent` l'en empêche.

## ⚠️ Avant d'écrire sur une carte

- **Trois codes faux bloquent la carte.** Le service lit d'abord le nombre d'essais restants et n'utilise jamais le dernier.
- Il propose `0000`, le code des cartes neuves. Si ce code est refusé, il le dit et laisse taper le bon.
- **Le code passe en clair** par la ligne téléphonique et par la passerelle. Il reste affiché pendant la saisie, car la ligne peut abîmer une touche et un chiffre faux coûterait un essai. Il est masqué dans le journal du serveur.
- Avant d'écrire, le service vérifie que la carte n'a pas changé et enregistre une copie. Ensuite, il relit et compare : tout le répertoire personnel, ou les fiches modifiées du second.
- N'utilisez que vos propres cartes. Le logiciel est fourni sans garantie.

Les copies de cartes et `journal.log` contiennent les répertoires lus : ce sont des données personnelles, à ne pas publier.

## Comment ça marche

```
Magis + carte  <-- ligne V.23 -->  MiniPavi  <-- WebSocket -->  serveur.py
```

1. `index.php`, le service MiniPavi, relie l'appel à `serveur.py`.
2. `serveur.py` ouvre une session avec le lecteur du Minitel.
3. Pour chaque opération, il charge un programme d'une cinquantaine d'octets au plus et le fait exécuter.
4. Le programme parle à la carte et renvoie le résultat.

Une page PHP seule ne suffit pas : MiniPavi ne rappelle un service que sur une touche de fonction, et ne lui transmet pas les réponses du lecteur. D'où ce serveur de dialogue, relié par WebSocket.

## Installation

Il faut son propre serveur [MiniPavi](https://github.com/ludosevilla/minipavi), sous Linux avec systemd, et Python 3.9 ou plus récent, sans module supplémentaire.

Sur le serveur MiniPavi :

```bash
git clone https://github.com/labbej27/minitel-magis-lecam.git
cd minitel-magis-lecam
sudo sh installe.sh /var/www/minitel     # le dossier web de vos services
```

Le script vérifie d'abord que tout est en place, puis installe :

1. le serveur de dialogue, dans `/opt/minitel-magis-lecam`, qui démarre avec la machine et n'écoute que sur `127.0.0.1:8191` ;
2. la page du service, `lecam/index.php`, dans le dossier web ;
3. le code `LECAM` dans l'annuaire de MiniPaviAcc (`/etc/minipavi/paviacc.conf`, ou le second argument). Si le code y est déjà, seule sa description est mise à jour. Le script montre la modification et demande confirmation.

On peut le relancer pour mettre à jour. `retire.sh` fait l'inverse et garde le journal et les copies de cartes, qui sont dans `/var/lib/minitel-lecam`.

La page de retour est une constante en tête de `index.php`.

Pour les réponses à 1200 bauds, un second script ajoute le modem et un menu vocal devant MiniPavi : `sudo sh modem/installe.sh`. Voir [docs/MODEM.md](docs/MODEM.md).

Il ne reste qu'à appeler MiniPavi depuis le Magis, carte insérée, et à demander `LECAM`.

### Sans installer, pour développer

```bash
python3 serveur.py              # écoute sur 127.0.0.1:8191, écrit à côté du programme
```

Depuis une autre machine que MiniPavi, un tunnel SSH suffit :

```bash
ssh -N -R 127.0.0.1:8191:127.0.0.1:8191 utilisateur@serveur-minipavi
```

## Sur le Minitel

| Menu | |
|---|---|
| **1** | lire et modifier le répertoire |
| **2** | lire et modifier le second répertoire |
| **3** | essai du lecteur : il affiche BONJOUR |
| **4** | remettre le répertoire choisi comme avant sa dernière écriture |

Dans un répertoire : **A** ajouter, **M** modifier, **S** supprimer, **E** écrire sur la carte. Rien n'est écrit avant **E** et la présentation du code.

Le second répertoire a ses propres limites : 10 caractères par nom, et un nombre de fiches fixé par la carte. Toutes les cartes n'ont pas ce fichier ; le service le signale.

### Annuler la dernière écriture (choix 4)

Avant chaque écriture, le serveur enregistre dans `copies/` le contenu d'avant et celui d'après. Le choix 4 relit la carte, la reconnaît à son contenu, montre ce qui va être remis, puis demande confirmation et le code. Il sert aussi à réparer une écriture interrompue.

Il fonctionne **même après avoir raccroché**, ou après un redémarrage du serveur. Ses limites :

- **Carte devenue vide** : l'annulation n'est possible que pendant le même appel. Rien ne distingue deux cartes vides, et le service pourrait montrer le répertoire de quelqu'un d'autre.
- **Carte modifiée ailleurs entre-temps** : en général, elle n'est plus reconnue et rien n'est écrit.
- **Un seul retour en arrière** : l'annulation est elle-même une écriture. Refaire le choix 4 juste après remet ce qui venait d'être annulé.

En cas de souci, `journal.log` contient tous les octets échangés, sauf le code.

## Les fichiers

| Fichier | Rôle |
|---|---|
| `lecam.py` | blocs, CRC, consignes, réponses, recoupement des copies abîmées |
| `carte.py` | programmes envoyés au lecteur, opérations sur la carte, format des fiches |
| `serveur.py` | serveur WebSocket, répétitions, menu |
| `editeur.py` | écrans et saisie |
| `index.php` | service MiniPavi |
| `installe.sh`, `retire.sh`, `annuaire.sh`, `minitel-lecam.service` | installation |
| `essais.py`, `essais_ecriture.py` | faux Magis, faux lecteur et fausse carte |
| `modem/` | modem retournable et menu vocal, décrits dans [docs/MODEM.md](docs/MODEM.md) |

Pour lancer les essais sans Minitel :

```bash
python3 serveur.py --port 8195 &
python3 essais.py 8195
python3 essais_ecriture.py 8195
```

Ils simulent aussi une ligne bruitée, des codes faux et une écriture interrompue.

## Remerciements

- **nathaantfm**, pour ses captures des échanges entre un Magis et une carte, et pour avoir montré que la ROM lit les cartes avec l'interpréteur LECAM.
- Le [forum du Musée du Minitel](https://forum.museeminitel.fr/t/les-mysteres-du-lecam-du-magis-club/1918), et ceux qui ont numérisé la STUCAM, le manuel CPLECAM et la ROM.
- **ludosevilla**, pour [MiniPavi](https://github.com/ludosevilla/minipavi).

Code écrit avec l'aide de Claude. Licence MIT, sauf la photo des cartes (CC BY 4.0, Minitel Research Lab, USA).
