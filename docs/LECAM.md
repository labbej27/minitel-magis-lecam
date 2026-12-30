# Commander le LECAM d'un Magis depuis un serveur

Ce document décrit, octet par octet, comment un serveur Minitel ouvre une session avec le lecteur de cartes d'un **Magis**, y charge un petit programme, l'exécute et récupère le résultat.

Il complète la STUCAM (Spécifications Techniques d'Utilisation du LECAM, août 1987). Ses parties 1 et 2 décrivent le protocole. La partie 3, qui donne le codage des instructions de l'interpréteur, reste introuvable à ma connaissance : les codes ci-dessous viennent donc de la ROM du Magis et d'essais.

Chaque information porte son degré de certitude :

| Marque | Sens |
|---|---|
| ✅ | exécuté par un vrai Magis, réponse relevée |
| 📖 | employé par les programmes internes de la ROM du Magis, pas encore essayé par un serveur |
| ❔ | déduit de la ROM ou de la doc, à confirmer |

Tous les octets sont en hexadécimal. « p. 80 » renvoie à la page de la STUCAM.

**Sommaire** : [En bref](#en-bref) · [Session](#1-ouvrir-la-session) · [Blocs](#2-le-format-des-blocs) · [Consignes](#3-les-consignes-serveur-vers-lecteur) · [Réponses](#4-les-réponses-lecteur-vers-serveur) · [Mémoire](#5-la-mémoire-de-linterpréteur) · [Instructions](#6-les-instructions) · [Programmes](#7-les-programmes-utiles) · [Pièges](#8-les-pièges-rencontrés) · [À explorer](#9-ce-qui-reste-à-explorer)

## En bref

Le dialogue minimal, relevé sur un vrai Magis :

```
serveur -> 1B 23 38                                     demande de connexion
lecteur <- 1B 23 39 0D                                  acquittement
serveur -> 1F 3C 44 50 50 4A 41 46 40 1F 3C 28 0D       mise en mode 81, rangée 24
lecteur <- 13 4C                                        demande de retournement du modem (à ignorer)
lecteur <- 1F 3C 77 60 ... 1F 3C 38 0D                  identification du lecteur et de la carte
serveur -> 1F 3C 44 ... 1F 3C 28 0D                     programme + ordre de l'exécuter
lecteur <- 1F 3C 77 60 ... 1F 3C 38 0D                  résultat
```

Sans la demande de connexion, le Magis affiche la trame comme du texte.

## 1. Ouvrir la session

| Sens | Octets | Rôle |
|---|---|---|
| serveur → lecteur | `1B 23 38` | demande de connexion, `23` est l'adresse du lecteur (p. 63) ✅ |
| lecteur → serveur | `1B 23 39 0D` | acquittement (p. 64) ✅ |

- La première consigne doit ensuite être la **mise en mode**.
- L'acquittement peut se perdre ou arriver abîmé. Le serveur peut continuer sans lui : cela marche. ✅
- Après la première mise en mode, le lecteur tente de retourner le modem pour émettre à 1200 bauds. Le serveur voit passer `13 4C`. S'il ne répond rien, le lecteur renonce au bout d'environ 3 secondes et émet au rythme de 75 bauds. ✅
- On peut refaire une demande de connexion et une mise en mode à tout moment. **La carte est alors remise à zéro** : un code déjà présenté n'est plus valable.

## 2. Le format des blocs

```
1F 3C IT [IC]  données codées en P/1/6  1F 3C 28     serveur vers lecteur
1F 3C IT [IC]  données codées en P/1/6  1F 3C 38     lecteur vers serveur
```

Un message contient un ou plusieurs blocs et se termine par `0D`. Un bloc porte au plus 96 octets utiles (p. 82), et 900 ms au plus séparent deux blocs (p. 83).

### L'octet IT (p. 80)

| Bit | Valeur | Sens |
|---|---|---|
| 6 | `40` | toujours à 1 |
| 4 | `10` | sens : 1 = lecteur vers serveur |
| 3 | `08` | 1 = le serveur n'attend pas de réponse |
| 2 | `04` | données TLV, codées en P/1/6 |
| 1 | `02` | CRC présent |
| 0 | `01` | octet IC présent |

Valeurs rencontrées : `44` (serveur, sans CRC) ✅, `46` (serveur, avec CRC) ✅, `74` (lecteur, sans CRC) ✅, `77` (lecteur, CRC et IC) ✅.

### L'octet IC

`6n` pour le bloc n°n émis la première fois, `7n` pour le même bloc répété.

### Le codage P/1/6 (p. 78)

La suite de bits est coupée en tranches de 6, chacune devenant un octet `40` à `7F`. La dernière tranche est complétée par des zéros. Au décodage, on garde la partie entière de n × 6 / 8 octets.

### Le CRC (p. 77)

Polynôme X16 + X12 + X5 + 1 (`1021`), registre à zéro au départ, calculé sur les données **avant** le codage P/1/6. Ses deux octets, poids fort en tête, s'ajoutent aux données et sont codés avec elles.

Exemple de la STUCAM : le CRC de `41 02 81 18` est `CD D8`. Le vrai lecteur emploie le même calcul dans les deux sens. ✅

### Les répétitions (p. 83)

| Sens | Octets | Sens de la demande |
|---|---|---|
| lecteur → serveur | `1F 3C 3A 6n 0D` | le lecteur redemande le bloc n ; le serveur doit le renvoyer avec IC = `7n` |
| serveur → lecteur | `1F 3C 2A 6n 0D` | le serveur redemande la réponse à partir du bloc n ✅ |

Redemander une réponse **ne réexécute pas** le programme, et cela peut se faire plusieurs fois de suite (4 fois au moins). ✅ C'est ce qui permet de présenter un code sans risquer de le présenter deux fois.

De son côté, le lecteur attend 10 secondes, redemande 3 fois, puis se déconnecte.

Avant d'abandonner une réponse, il faut attendre que la ligne se taise. Une répétition encore en route passerait pour la réponse à la consigne suivante. Mes essais sur simulateur l'ont montré : une fiche disparaissait de la liste, sans aucune erreur.

## 3. Les consignes (serveur vers lecteur)

Elles sont au format TLV : type, longueur, valeur. Plusieurs consignes peuvent se suivre dans un message ; celle qui appelle une réponse (LI) doit être la dernière.

| Type | Nom | Valeur | |
|---|---|---|---|
| `41` | CM, mise en mode | mode, rangée | ✅ |
| `43` | C1, chargement | adresse (2 octets), données (92 au plus) | ✅ |
| `45` | C2, suite du chargement | données | doc p. 91 |
| `46` | C3, copie d'un programme résident | numéro | doc p. 92 |
| `47` | LI, exécution | adresse (2 octets) | ✅ |

Les consignes de chiffrement et de signature existent aussi dans la STUCAM. Ce projet ne s'en sert pas.

### L'octet de mode de CM (p. 89) : `d....tce`

| Bit | Valeur | Effet à 1 |
|---|---|---|
| d | `80` | le lecteur gère le Minitel : aiguillages, modem, curseur |
| t | `04` | état du lecteur (EL) joint à chaque réponse |
| c | `02` | état de la carte (EC) joint à chaque réponse |
| e | `01` | CRC et IC dans les réponses du lecteur |

- `81` avec la rangée `18` (24) est le mode employé ici. ✅
- Avec d = 0, le Magis n'a pas répondu lors du seul essai fait.

## 4. Les réponses (lecteur vers serveur)

| Type | Nom | Contenu |
|---|---|---|
| `70` | IL, identification | matériel, version, logiciel, version |
| `76` | RZ, remise à zéro de la carte | octets historiques, ME1, ME2, MDC |
| `72` | EL, état du lecteur | voir ci-dessous |
| `74` | EC, état de la carte | ME1, ME2, MDC |
| `78` | SE, données envoyées par SEND | jusqu'à 32 octets par SEND |

**Identification** : le Magis répond `05 00 05 00`. ✅ La STUCAM donne `01 00 01 02` pour le LECAM 100 et `01 01 01 03` pour le LECAM 101.

**Carte** : une carte Magis donne `26 BF 00 F0 00 00 83 90 00`, suivi du MDC `00`. ✅ Ce sont les derniers octets de son ATR `3B 39 11 00 26 BF 00 F0 00 00 83 90 00`. Sans carte, RZ est absent.

**État du lecteur** (p. 110) : un octet ME, puis des précisions selon ses bits.

| Bit de ME | Sens | Octets ajoutés |
|---|---|---|
| `01` | erreur de consigne | 2 |
| `02` | carte présente | aucun |
| `04` | erreur de l'interpréteur | code, adresse (2 octets) |
| `08` | erreur de transmission | 1 |

Codes d'erreur de l'interpréteur : `80` instruction inexistante, `81` pile d'adresses, `82` sortie de la zone programme, `83` et `85` tampon de paramètres plein ou vide, `84` sortie des registres, `88` violation de la zone locale, `90` syntaxe, `A0` opération impossible, `C0` délai de clavier écoulé. Seul `81` a été rencontré en vrai ; les autres valeurs sont lues sur un scan peu net. ❔

> **Une réponse réduite à `0D` est un succès** (p. 115). Avec t = 0, sans erreur et sans SEND, le lecteur n'a rien d'autre à dire. Une passerelle qui retire les `0D`, comme MiniPavi, la rend invisible : mieux vaut que chaque programme se termine par un SEND.

## 5. La mémoire de l'interpréteur

| Adresses | Contenu |
|---|---|
| `000`-`2FF` | programme, 768 octets |
| `300`-`3FF` | registres `R00` à `RFF` |

Les registres `R07` à `R2E` servent d'interface avec la carte (p. 122-123) :

| Registre | Rôle |
|---|---|
| `R07` | classe de la carte : `A0` pour une carte Magis |
| `R08` | instruction |
| `R09`-`R0A` | P1, P2 |
| `R0B` | longueur |
| `R0C`-`R0D` | ME1, ME2 (SW1, SW2), valables si `R0E` vaut 0 |
| `R0E` | MDC, état du coupleur : `00` = tout va bien, `E2` carte muette, `F7` carte arrachée |
| `R0F`-`R2E` | données, 32 octets au plus |

Un ordre peut envoyer **29 octets** au plus à la carte et en recevoir **32** (p. 121).

La mise en mode peut faire charger un programme résident en mémoire : il faut donc charger le sien **après** avoir reçu la réponse à CM.

## 6. Les instructions

Les noms sont ceux du compilateur CPLECAM. Les codes viennent de la table des instructions de la ROM `Magis-BG2-27C2001-EB33` : à l'adresse `5CC9`, 2 octets par code, vers des routines situées dans la banque 5.

`n` est une longueur moins un, `Rd` et `Rs` des numéros de registres, `adr` une adresse sur 2 octets.

### Les instructions employées par ce projet

| Code | Nom | Codage | |
|---|---|---|---|
| `5n` | LDR | `5n Rd` données (n+1 octets) | ✅ |
| `0A` | INPUT, la carte répond des données | `0A INS Ra longueur Rte` | ✅ |
| `0B` | OUTPUT, on envoie des données à la carte | `0B INS Ra longueur Rs Rte` | ✅ |
| `10` | IF | `10 mode\|n adr Rs` valeurs | ✅ modes `90` et `B0` |
| `19` | SEND, envoi au serveur | `19 type\|n` opérande | ✅ type `40` |
| `1A` | DISP, affichage sur l'écran | `1A type\|n` opérande | ✅ type `20` |
| `17` | STOP | `17` | ✅ |
| `13` | RET, retour de sous-programme | `13` | ✅ erreur `81` sans appel |
| `8n` | ADD | `8n Rd Rs`, ou `(8+n) Rd` valeurs, par exemple `88 09 01` = R09 + 1 | ✅ `88`, les autres 📖 |
| `0E` | MHT, carte hors tension | `0E` | 📖 |
| `0F` | MST, carte sous tension | `0F Rte` | 📖 |

- **Ra** désigne deux registres qui contiennent P1 et P2 (ici toujours `09`).
- **Rte** désigne une *table d'état*, qui permet de se brancher selon SW1 et SW2. Un registre à `00` donne une table vide : l'exécution continue et le programme teste lui-même `R0C` et `R0D`. ✅
- **Type d'opérande** de SEND et DISP : `20` valeurs immédiates, `40` registres, `60` zone programme, `00` message chaîné. Avec `n` au plus égal à `1F`, donc 32 octets.
- **DISP** écrit à la position courante du curseur. ✅

### Les modes de IF

| Mode | Condition du saut | |
|---|---|---|
| `90` | registres égaux aux valeurs | ✅ |
| `B0` | registres différents des valeurs | ✅ |
| `80` | registres égaux à d'autres registres | ❔ |

Le quartet bas est la longueur moins un : `10 B1 80 0D 0C 90 00` saute si R0C-R0D est différent de `90 00`.

### Les adresses

Si le bit 15 est à 1, l'adresse est **relative au début de l'instruction**, sur 15 bits signés : `80 0A` = 10 octets plus loin ✅, `FF E2` = 30 octets avant ✅. Sinon, elle est absolue.

### Les autres codes reconnus

| Code | Nom | Codage | |
|---|---|---|---|
| `6n` | TRR, copie de registres | `6n Rd Rs` | 📖 |
| `9n` | SUB | comme ADD, par exemple `98 06 01` | 📖 |
| `Cn` | AND | par exemple `C8 0F EC` | 📖 |
| `11` | GOTO | `11 adr` | 📖 |
| `12` | CALL | `12 adr` | 📖 |
| `20` | NOP | `20` | 📖 |
| `00` | READ | `00 INS Ra Rte`, longueur dans R06 | ❔ |
| `16` | ONERR | `16 adr` | ❔ |
| `18` | ABORT | `18` code | ❔ |
| `1B` | ENTER, saisie au clavier | `1B mode\|n Rd adr` | ❔ |
| `1C`, `1D` | DIAL, VALID | non décodés | ❔ |
| `7B` | SCR, envoi de `0D` | `7B` | ❔ |
| `7D` | SENDC, envoi chiffré | non utilisé | ❔ |
| `7E` | MD, mode distant | `7E` | ❔ |

Le Magis a aussi des instructions `AE` et `A0` à `B7` qui semblent lui être propres. Je ne les ai pas décodées.

## 7. Les programmes utiles

### Afficher BONJOUR ✅

```
1A 26 42 4F 4E 4A 4F 55 52    DISP immédiat, 7 octets : BONJOUR
17                            STOP
```

Trame complète, chargement en 0 et exécution :

```
1F 3C 44 50 70 70 40 40 41 68 66 50 64 7D 4E 52 64 7D 55 54 61 5D 47 40 60 40 40 1F 3C 28 0D
```

Avec `13` (RET) à la place de `17`, le texte s'affiche aussi, mais le lecteur répond `72 04 06 81 00 09` : carte présente, erreur `81`, à l'adresse 9.

### Sélectionner le répertoire 6F11 ✅

```
50 90 00                R90 = 00          table d'état vide
50 07 A0                R07 = A0          classe des cartes Magis
51 09 00 00             R09-R0A = 00 00   P1, P2
51 0F 3F 00             R0F = 3F00
0B A4 09 02 0F 90       OUTPUT : A0 A4 00 00 02 3F 00
51 0F 7F 10             R0F = 7F10
0B A4 09 02 0F 90       OUTPUT : A0 A4 00 00 02 7F 10
51 0F 6F 11             R0F = 6F11
0B A4 09 02 0F 90       OUTPUT : A0 A4 00 00 02 6F 11
19 45 09                SEND R09 à R0E
17                      STOP
```

Trame complète, avec CRC :

```
1F 3C 46 50 72 78 40 40 45 42 50 40 45 40 47 68 45 44 49 40 40 41 51 43 73 7C 40 42
7A 50 49 40 60 7E 50 54 50 7D 7F 44 40 6E 64 42 50 48 4F 64 45 44 4F 5B 71 44 4B 69
40 64 42 43 79 40 59 51 50 64 57 51 70 48 40 40 45 7E 69 1F 3C 28 0D
```

Réponse décodée : `78 06 00 00 02 9F 0F 00`, soit P1 P2 = `00 00`, longueur `02`, SW = `9F 0F` (15 octets disponibles), MDC = `00`.

> **Renvoyer R09 à R0E en tête de chaque réponse** coûte 6 octets, mais donne d'un coup l'adresse, SW1, SW2 et le MDC. L'adresse permet de rejeter une réponse qui ne serait pas celle attendue.

### Lire 26 octets ✅

```
50 90 00  50 07 A0
51 09 00 00             décalage 0000 dans le fichier
0A B0 09 1A 90          INPUT : A0 B0 00 00 1A
10 90 80 0A 0F FF       IF R0F = FF, saute 10 octets plus loin
19 5F 09                SEND R09 à R28 : en-tête et 26 octets lus
17                      STOP
19 45 09                bloc vide : l'en-tête seul
17                      STOP
```

À 75 bauds, 26 octets utiles prennent environ 8 secondes. Ne pas transmettre un bloc vide fait gagner du temps. Le même programme avec `C0` au lieu de `B0` fait un GET RESPONSE.

### Connaître le nombre d'essais du code ✅

Sélectionner `3F00`, puis GET RESPONSE. L'octet 18, compté à partir de 0, vaut `8x`, où x est le nombre d'essais restants. **Cela ne consomme aucun essai.** Réponse relevée :

```
00 00 00 00 3F 00 01 00 04 00 00 00 15 01 02 05 04 00 83 8A 00 00 00 00 83 83
                                                      ^^ 3 essais restants
```

### Présenter le code ✅

> ⚠️ Trois codes faux bloquent la carte. Lisez d'abord le nombre d'essais restants, et ne renvoyez jamais ce programme automatiquement.

```
50 90 00  50 07 A0
51 09 00 01                        P1 P2 = 00 01 : CHV1
57 0F 30 30 30 30 FF FF FF FF      « 0000 » en ASCII, complété par FF
0B 20 09 08 0F 90                  OUTPUT : A0 20 00 01 08
57 0F FF FF FF FF FF FF FF FF      efface le code des registres
19 45 09  17                       SEND, STOP
```

Les programmes internes de la ROM emploient la même suite, effacement compris (vers `5501`). Réponse relevée : `00 01 08 90 00 00`, code accepté. SW vaut `98 04` si le code est refusé, `98 40` si la carte est bloquée.

### Écrire ✅

Le code doit avoir été présenté depuis la dernière mise en mode, et `6F11` être le fichier sélectionné (ici, il l'est avant le code).

```
50 90 00  50 07 A0
51 09 00 A7                                décalage 00A7 (167)
5B 0F 05 06 00 45 53 53 41 49 01 02 81 1F  fiche « ESSAI », 811
0B D6 09 0C 0F 90                          OUTPUT : A0 D6 00 A7 0C
19 45 09  17                               SEND, STOP
```

Première écriture réussie le 30 décembre 2026 : une fiche de 14 octets à ce même décalage, réponse `00 A7 0E 90 00 00`. L'exemple ci-dessus suit le même programme avec un autre contenu.

Le format des fiches est décrit dans [minitel-magis-repertoire](https://github.com/labbej27/minitel-magis-repertoire#format-dune-fiche-répertoire).

### Chercher la première fiche non vide ✅

Dans un fichier à enregistrements comme `6F3A`, transmettre chaque fiche vide coûterait plusieurs secondes. Ce programme les saute dans le lecteur, sans rien envoyer. Ici, il part de la fiche 3 d'un fichier de 10 fiches de 24 octets, déjà sélectionné :

```
     50 90 00  50 07 A0
     51 09 03 04             fiche 3, mode absolu
 0   0A B2 09 18 90          INPUT : A0 B2 03 04 18
 5   10 B0 80 1F 0C 90       IF SW1 (R0C) différent de 90, va en 36
11   10 B0 80 0C 0F FF       IF le nom ne commence pas par FF, va en 23
17   10 90 80 0A 19 FF       IF l'octet de longueur vaut FF, va en 27
23   19 5D 09  17            fiche trouvée : SEND R09 à R26, STOP
27   88 09 01                R09 = R09 + 1
30   10 B0 FF E2 09 0B       IF R09 différent de 11, retour en 0
36   19 45 09  17            fin : l'en-tête seul
```

Réponse relevée quand les fiches 3 à 10 sont vides : `0B 04 18 90 00 00`. R09 vaut 11 : le lecteur a fait huit tours de boucle. En une demande, on sait donc qu'il ne reste plus de fiche.

### Lire plusieurs morceaux par réponse ✅

Vérifié sur mon Magis le 30 décembre 2026 : jusqu'à 9 blocs dans une réponse, pour le répertoire `6F11`. La version pour `6F3A` (`prog_fiches`) parcourt aussi ma carte, mais ce répertoire y est vide : avec des fiches, elle n'a tourné que sur simulateur. Le service ne le fait que si la réponse à la mise en mode arrive à 1200 bauds, ce que MiniPavi ne permet pas.

Le programme boucle : INPUT, SEND de l'en-tête et des 26 octets lus, puis ADD (`88 0A 1A`) sur l'adresse basse. Il finit par un SEND de l'en-tête seul, qui sert de marque de fin. Chaque SEND donne un bloc numéroté, 15 au plus. Le serveur garde les blocs justes et redemande à partir du premier qui manque (`1F 3C 2A 6n 0D`). L'adresse contenue dans chaque bloc permet de vérifier qu'il est à sa place. Si la série échoue, le service reprend la lecture morceau par morceau. Voir `prog_serie` et `prog_fiches` dans `carte.py`.

### Écrire une fiche du second répertoire ✅

Le service lit et écrit ce répertoire sur une vraie carte, depuis un vrai Magis, depuis le 30 décembre 2026. L'exemple ci-dessous suit le même programme avec un autre contenu. Réponse relevée : `01 04 18 90 00 00`.

`6F3A` est un fichier à enregistrements : on écrit une fiche entière avec UPDATE RECORD (`DC`), P1 = numéro de la fiche, P2 = `04`. Le code doit avoir été présenté, comme ci-dessus. Ici, une fiche de 24 octets, « ESSAI », 811 :

```
50 90 00  50 07 A0
51 09 01 04                                          fiche 1, mode absolu
5F 0F 45 53 53 41 49 FF FF FF FF FF 03 80 18 F1 FF FF   16 premiers octets
57 1F FF FF FF FF FF FF FF FF                        8 derniers
0B DC 09 18 0F 90                                    OUTPUT : A0 DC 01 04 18
19 45 09  17                                         SEND, STOP
```

| Octets | Contenu |
|---|---|
| 10 | nom, complété par `FF` |
| 1 | longueur : TON et numéro |
| 1 | TON, `80` ici |
| 10 | numéro en BCD, chiffres inversés deux à deux, complété par `F` |
| 2 | CCP et EXT1, `FF` si inutilisés |

Une fiche vide ne contient que des `FF`. Si EXT1 ne vaut pas `FF`, la fin du numéro est dans un autre fichier : le service montre la fiche mais refuse de la modifier. SW vaut `94 xx` si la carte n'a pas ce fichier.

## 8. Les pièges rencontrés

1. **Deux SEND donnent deux blocs** (IC `60` puis `61`), chacun avec son CRC. ✅ Un seul SEND de 32 octets au plus par programme simplifie tout.
2. **La ligne montante est bruitée.** Sur la mienne, 2 à 3 % des octets reçus à 75 bauds sont faux ou perdus : la plupart des réponses longues arrivent abîmées. Les erreurs changent d'une copie à l'autre. En alignant deux ou trois copies et en laissant le CRC trancher, on reconstitue la réponse (`recoupe` dans `lecam.py`).
3. **Sans CRC, un octet perdu passe inaperçu.** Le décalage donne des données fausses, mais plausibles. Demander toujours e = 1.
4. **La fin d'une réponse ressemble à des touches.** En P/1/6, tout est entre `40` et `7F`, donc des lettres. Après une erreur, attendre que la ligne se taise avant d'écouter le clavier.
5. **Un `0D` isolé suit la réponse** et peut arriver après l'envoi suivant du serveur.
6. **La carte peut redémarrer en cours de route**, sans doute sur un faux contact. Plus aucun fichier n'est alors sélectionné et la lecture suivante est refusée (`94 00`), même si l'écriture a réussi. Le service resélectionne le fichier une fois avant de relire.
7. **Une page envoyée dès la connexion peut être avalée** par la passerelle MiniPavi. Attendre une demi-seconde.

## 9. Ce qui reste à explorer

- Le **Magis Club** et un **LECAM externe** répondent-ils aux mêmes trames ? Rien n'a encore été essayé.
- La saisie au clavier gérée par le lecteur (ENTER). Le code pourrait alors être tapé et présenté sans jamais passer par la ligne.
- Le retournement du modem fait passer les réponses de 75 à 1200 bauds. Il marche avec mon Magis et un modem d'essai, qui n'est pas dans ce dépôt : 10 fiches lues en 15 s au lieu de 2 min 30, un ajout vérifié en 37 s au lieu de 3 min 40.
- Les instructions `AE` et `A0` à `B7`.

## Sources

- STUCAM, France Télécom, 25 août 1987, parties 1 et 2.
- Manuel du compilateur CPLECAM, de P. Chour : noms et syntaxe des instructions.
- Fil [« Les mystères du LECAM du Magis Club »](https://forum.museeminitel.fr/t/les-mysteres-du-lecam-du-magis-club/1918) du forum du Musée du Minitel. **nathaantfm** y a publié les échanges capturés entre un Magis et une carte, et a montré que la ROM lit les cartes avec des programmes écrits pour l'interpréteur LECAM. C'est ce qui m'a mis sur la piste.
- ROM `Magis-BG2-27C2001-EB33`, étudiée pour l'interopérabilité. Elle n'est pas distribuée ici.
