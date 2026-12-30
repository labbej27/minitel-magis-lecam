# Le modem retournable

Le lecteur du Magis répond d'habitude à 75 bauds. Il sait pourtant demander au modem du Minitel de se **retourner** : pendant sa réponse, c'est lui qui émet à 1200 bauds, et le serveur qui passe à 75. La passerelle MiniPavi ne connaît pas cet échange. Ce dossier contient un modem V23 logiciel qui le fait, branché sur Asterisk.

| Avec mon Magis, 10 fiches | À 75 bauds, par MiniPavi | Avec retournement |
|---|---|---|
| Lire le répertoire | 2 min 30 | **15 s** |
| Ajouter une fiche, avec les vérifications | 3 min 40 | **37 s** |

## Où en est-on ?

| | Simulateur | Vrai Magis |
|---|---|---|
| Retournement et longues réponses | ✅ | ✅ le 30 décembre 2026, 28 retournements sur 28 au dernier long appel, avec une première version branchée par SIP |
| Récepteur `v23.c` | ✅ | ✅ relit sans perte les caractères enregistrés pendant ces appels |
| Menu vocal, connexion et premier retournement avec la version de ce dépôt, par AudioSocket | ✅ | ✅ par le réseau téléphonique |
| Correction d'erreurs dans le sens 1200 bauds, ajoutée après ce premier appel, où la ligne était trop mauvaise | ✅ | ✅ mise en route, puis retournement réussi ; les durées sur cette ligne ne sont pas encore relevées |

## L'échange, pas à pas

Porteuses V23 :

| Voie | Repos (1) | Travail (0) |
|---|---|---|
| 1200 bauds | 1300 Hz | 2100 Hz |
| 75 bauds | 390 Hz | 450 Hz |

**Le premier retournement est demandé par le lecteur**, juste après la mise en mode :

| | Minitel | Serveur |
|---|---|---|
| 1 | envoie `13 4C` à 75 bauds : le lecteur veut répondre à 1200 | |
| 2 | | répond `1B 39 6C` (PRO1 RET1), et **garde sa porteuse 1300 Hz** |
| 3 | coupe son 390 Hz et émet à 1200 bauds | |
| 4 | | voit disparaître le 390 Hz, coupe le 1200 et émet 390 Hz |
| 5 | reconnaît le 390 Hz (40 ms), envoie `13 51` à 1200 bauds | |
| 6 | envoie la réponse du lecteur, puis `13 4D` | |
| 7 | | coupe le 390 Hz (20 ms au moins), émet 1300 Hz |
| 8 | reconnaît le 1300 Hz (40 ms), envoie `13 51` à 75 bauds | |
| 9 | | peut de nouveau émettre |

**Les suivants se font sans rien demander.** Dès que le Minitel a reçu un message qui attend une réponse (`1F 3C 28 0D`, ou une demande de répétition `1F 3C 2A 6n 0D`), il passe directement à l'étape 3.

Les délais de la STUM 1B sont courts :

- **440 ms** sans porteuse reconnue, et le Minitel raccroche ;
- **220 ms** pour voir revenir le 1300 Hz après l'étape 7, sinon il se retourne de nouveau ;
- **20 ms** de trou dans le 390 Hz suffisent à le faire revenir à 1200/75 trop tôt.

L'aller-retour de la ligne est compris dans les 440 ms. En simulation, 340 ms passent et 400 ms ne passent pas. Sur ma ligne, l'acquittement de l'étape 5 arrive 240 à 300 ms après le retournement.

## La correction d'erreurs

Les durées du tableau viennent d'appels restés sur mon réseau local. Au premier appel par le réseau téléphonique, le Minitel recevait des caractères faux : il renvoie alors `1A` (SUB) pour chacun, et le lecteur redemande la consigne. MiniPavi a la même ligne, mais emploie la procédure de correction d'erreurs du Minitel (PCE). Ce modem aussi, maintenant.

- Le serveur envoie `1B 3A 69 44` (PRO2 START PROCEDURE), le Minitel répond `1B 3A 73` et son octet d'état.
- Tout part ensuite par blocs de 17 octets : 15 de données, un CRC, un NUL.
- Sur un bloc faux, le Minitel envoie `15 4n`. On reprend au bloc n, précédé de `16 16 4n`.
- **Le retournement arrête la correction.** Elle reprend seule au retour, au bloc 0. Une réponse du lecteur n'est donc pas protégée par elle, mais par son propre CRC.
- Il ne faut surtout pas se retourner avant d'avoir vu partir le 390 Hz : le Minitel peut encore redemander le dernier bloc.

Si le Minitel ne répond pas à cinq ordres de mise en route, l'appel continue sans correction. L'option `--sans-correction` s'en passe.

## Ce que j'ai appris en route

1. **Ne pas couper sa porteuse avant d'avoir vu partir celle du Minitel.** Ma première version se retournait dès l'ordre RET1 envoyé. Un ordre abîmé, et le Minitel, resté à 1200/75, perdait la porteuse et raccrochait. Le modem attend maintenant l'étape 3, renvoie l'ordre jusqu'à trois fois, puis continue à 75 bauds.
2. **Notre propre écho revient sur la voie qu'on écoute.** Juste après le retournement, le serveur relit la fin du message qu'il vient d'envoyer à 1200 bauds. Il ignore donc tout jusqu'au `13 51`, ou jusqu'au début d'un bloc du lecteur.
3. **Le 390 Hz qu'on émet gêne la réception à 1200 bauds.** Un filtre réjecteur l'enlève.
4. **Un récepteur sans détection de porteuse invente des caractères** pendant les silences. `v23.c` compare le niveau à celui que l'appelant a d'habitude.
5. **L'émission ne doit jamais s'arrêter**, même si un paquet manque à la réception. Le modem a sa propre horloge et remplace la trame absente par du silence.

## Les fichiers

| Fichier | Rôle |
|---|---|
| `modem/v23.c`, `v23.py` | modulation et démodulation V23 dans les deux sens, sans bibliothèque |
| `modem/pont.py` | les états du retournement : du son en entrée, du son en sortie |
| `modem/pce.py` | la correction d'erreurs : blocs, CRC, répétitions |
| `modem/modem.py` | reçoit les appels d'Asterisk par AudioSocket, 4 à la fois |
| `modem/liaison.py` | relie l'appel au service LECAM (`serveur.py`), par WebSocket |
| `modem/extensions_lecam.conf` | le menu vocal |
| `modem/essais_modem.py` | faux Magis et ligne simulée |

`serveur.py` ne change pas. Il mesure la vitesse de la première réponse et choisit lui-même les réponses longues ou courtes.

## Installation

Sur le serveur MiniPavi, où tournent déjà Asterisk et le service LECAM (voir le [README](../README.md#installation)). Il faut `gcc` et les modules d'Asterisk `app_audiosocket`, `app_read` et `format_wav`.

```bash
sudo sh modem/installe.sh
```

Le script vérifie tout avant de commencer, compile le modem, puis montre la modification de `/etc/asterisk/extensions.conf` et demande confirmation. Il garde une sauvegarde, et remet l'ancien fichier si Asterisk n'accepte pas le nouveau. `sudo sh modem/retire.sh` enlève tout.

Le script attend le contexte `[minipavi]` de l'exemple fourni avec MiniPavi. Il y ajoute une ligne, avant les réglages de volume :

```
exten => s,n,Gosub(menu-lecam,s,1)
```

L'appelant entend alors le menu :

- **1** : le service LECAM, par ce modem ;
- **aucune touche pendant 3 secondes, ou une autre touche** : MiniPavi, comme avant ;
- si le modem est arrêté ou occupé, une annonce le dit et l'appel continue vers MiniPavi.

Tous les appels attendent donc environ 14 secondes de plus. Il faut un téléphone à fréquences vocales pour taper 1, puis appuyer sur Connexion/Fin à la tonalité.

L'annonce est celle de ma passerelle. Pour la vôtre, remplacez `modem/voix/menu.wav` avant l'installation (WAV mono, 8 kHz, 16 bits).

Le code `LECAM` de l'annuaire reste utilisable. Quand le modem est installé, il affiche d'abord une page qui conseille de rappeler et de taper 1. **Suite** continue quand même par MiniPavi, à 75 bauds.

Le journal du modem : `journalctl -u minitel-lecam-modem -f`. La ligne de fin compte les blocs répétés, qui disent la qualité de la ligne. Il ne contient ni le numéro de l'appelant ni les octets échangés.

> ⚠️ L'option `--sons DOSSIER` de `modem.py` enregistre les appels, pour chercher une panne. **On peut y retrouver le code de la carte.** Elle est désactivée par défaut.

## Essais

```bash
gcc -O2 -shared -fPIC -o modem/libv23.so modem/v23.c -lm
python3 modem/essais_modem.py
```

Huit appels en parallèle, un peu plus d'une minute : lecture, écriture, lignes lentes, écho, friture, paquets perdus, Minitel qui ne comprend pas l'ordre de se retourner.

## Sources

- STUM 1B, France Télécom : « Retournement du modem » et « Procédure de correction d'erreur ».
- STUCAM, France Télécom, 25 août 1987, p. 85 à 87.
- Voix du menu : synthèse [Piper](https://github.com/OHF-Voice/piper1-gpl), voix `fr_FR-siwis-medium`, entraînée sur le corpus [SIWIS](https://datashare.is.ed.ac.uk/handle/10283/2353) (CC BY 4.0).
