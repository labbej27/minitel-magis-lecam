"""Messages échangés avec le LECAM (STUCAM, 25 août 1987 : p. 63-64, 75-93, 108-112)."""

import itertools
from collections import Counter

CONNEXION = b"\x1b\x23\x38"        # demande de connexion au lecteur (adresse 2/3)
ACQUITTEMENT = b"\x1b\x23\x39"     # sa réponse
DEBUT, FIN_SERVEUR, FIN_LECTEUR = b"\x1f\x3c", b"\x1f\x3c\x28", b"\x1f\x3c\x38"
REPETER = b"\x1f\x3c\x3a"          # le lecteur redemande un bloc : + IC
TRANSPARENT, FIN_TRANSPARENT = b"\x1b\x25\x3f", b"\x1b\x2f\x3f"
REDEMANDE = b"\x1f\x3c\x2a\x60\r"  # le serveur redemande la réponse depuis le bloc 0
RETOURNEMENT = b"\x13\x4c"         # le Minitel propose de retourner son modem

GERE_MINITEL = 0x80                # bit d de la mise en mode
AVEC_CRC = 0x01                    # bit e : le lecteur ajoute IC et CRC à ses réponses
# Instructions (codes relevés dans la ROM du Magis, table 0x5CC9, et essai du 2026-12-29).
STOP = b"\x17"                     # 0x13 est un retour de sous-programme : erreur 81 sans appel


def affiche(texte):
    """DISP immédiat, 1 à 32 octets (CPLECAM : DISP 26H,'BONJOUR')."""
    assert 1 <= len(texte) <= 32
    return bytes((0x1a, 0x20 | len(texte) - 1)) + texte


BONJOUR = affiche(b"BONJOUR") + STOP
VU = b"\x19\x21OK"                 # SEND immédiat : message « OK » au serveur
LONG = affiche(b"BONJOUR DEPUIS LE LECAM DU MAGIS") + STOP


def code_p16(data):
    bits = "".join(f"{b:08b}" for b in data)
    bits += "0" * (-len(bits) % 6)
    return bytes(0x40 | int(bits[i:i + 6], 2) for i in range(0, len(bits), 6))


def decode_p16(data):
    bits = "".join(f"{b & 63:06b}" for b in data)
    return bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits) - 7, 8))


def consigne(genre, valeur):
    return bytes((genre, len(valeur))) + valeur


def mise_en_mode(mode, rangee=24):
    return consigne(0x41, bytes((mode, rangee)))


def charge(adresse, programme):
    assert len(programme) <= 92
    return consigne(0x43, adresse.to_bytes(2, "big") + programme)


def execute(adresse):
    return consigne(0x47, adresse.to_bytes(2, "big"))


def message(consignes, repete=None, avec_crc=False):
    """Un bloc TLV qui demande une réponse. repete : IC redemandé par le lecteur."""
    it = 0x46 if avec_crc else 0x44
    entete = bytes((it,)) if repete is None else bytes((it | 1, 0x70 | repete & 15))
    if avec_crc:
        consignes += crc(consignes).to_bytes(2, "big")
    return DEBUT + entete + code_p16(consignes) + FIN_SERVEUR + b"\r"


def crc(data):
    """X16+X12+X5+1, départ 0 ; exemple de la p. 77 : 41 02 81 18 -> CD D8."""
    c = 0
    for b in data:
        c ^= b << 8
        for _ in range(8):
            c = (c << 1 ^ 0x1021 if c & 0x8000 else c << 1) & 0xFFFF
    return c


def lit_reponse(recu, crc_exige=False):
    """Premier message complet du lecteur dans recu : liste de (type, valeur), None s'il
    n'est pas complet, "abimee" si son CRC ou ses longueurs sont faux."""
    debut = recu.find(DEBUT)
    while debut >= 0 and (len(recu) < debut + 3 or recu[debut + 2] & 0x50 != 0x50):
        debut = recu.find(DEBUT, debut + 1)
    fin = recu.find(FIN_LECTEUR, debut + 3)
    if debut < 0 or fin < 0:
        return None
    it, corps = recu[debut + 2], recu[debut + 3:fin]
    corps = corps[it & 1:]                      # octet IC
    if not it & 4 or crc_exige and not it & 2:
        return "abimee"                         # nos programmes ne répondent qu'en TLV
    data, elements = decode_p16(corps), []
    if it & 2:                                  # CRC : 2 octets, codés avec les données
        if len(data) < 3 or crc(data):
            return "abimee"
        data = data[:-2]
    while data:
        if len(data) < 2 or len(data) < 2 + data[1] or not 0x70 <= data[0] <= 0x7F:
            return "abimee"
        elements.append((data[0], data[2:2 + data[1]]))
        data = data[2 + data[1]:]
    return elements


def redemande(bloc):
    """Le lecteur renvoie sa réponse à partir de ce bloc, sans rien réexécuter."""
    return DEBUT + bytes((0x2a, 0x60 | bloc)) + b"\r"


def lit_blocs(recu):
    """Blocs justes d'une longue réponse, à leur rang : {rang: éléments}."""
    r, i = {}, recu.find(DEBUT)
    while i >= 0:
        fin = recu.find(FIN_LECTEUR, i + 3)
        if fin < 0:
            break
        bloc, i = recu[i:fin + 3], recu.find(DEBUT, fin + 3)
        if len(bloc) < 8 or bloc[2] & 0x57 != 0x57 or bloc[3] & 0x60 != 0x60:
            continue
        elements = lit_reponse(bloc, True)
        if isinstance(elements, list) and elements:
            r.setdefault(bloc[3] & 15, elements)
    return r


def recoupe(copies, essais=512):
    """Reconstitue un message à partir de plusieurs copies abîmées (octets faux ou perdus).

    Les copies sont alignées en colonnes ; là où elles diffèrent, on essaie les valeurs
    vues (None = octet absent), la plus fréquente d'abord, et le CRC décide."""
    colonnes = [Counter((o,)) for o in copies[0]]
    for n, c in enumerate(copies[1:], 1):
        colonnes = _ajoute(colonnes, c, n)
    # Dans les données tous les octets valent 40 à 7F ; une perte est plus probable qu'un ajout.
    choix = [sorted(v, key=lambda o: (-v[o], o is None, (o or 0) < 0x40)) for v in colonnes]
    if len(choix) > 3 and set(choix[3]) == {0x60, 0x70}:
        choix[3] = choix[3][:1]                 # IC : première émission ou répétition
    for combinaison in itertools.islice(itertools.product(*choix), essais):
        m = bytes(o for o in combinaison if o is not None)
        if len(m) > 2 and m[2] & 2 and isinstance(r := lit_reponse(m), list) and r:
            return r
    return None


def _ajoute(colonnes, copie, n):
    """Aligne une copie sur les n précédentes (distance d'édition) et rend les colonnes complétées."""
    la, lb = len(colonnes), len(copie)
    d = [[i + j if not i or not j else 0 for j in range(lb + 1)] for i in range(la + 1)]
    for i in range(1, la + 1):
        for j in range(1, lb + 1):
            d[i][j] = min(d[i - 1][j - 1] + (copie[j - 1] not in colonnes[i - 1]), d[i - 1][j] + 1, d[i][j - 1] + 1)
    i, j, sortie = la, lb, []
    while i or j:
        if i and j and d[i][j] == d[i - 1][j - 1] + (copie[j - 1] not in colonnes[i - 1]):
            i, j = i - 1, j - 1
            v, o = colonnes[i], copie[j]
        elif i and d[i][j] == d[i - 1][j] + 1:
            i -= 1
            v, o = colonnes[i], None
        else:
            j -= 1
            v, o = Counter({None: n}), copie[j]
        v[o] += 1
        sortie.append(v)
    return sortie[::-1]


def explique(genre, v):
    h = v.hex(" ").upper()
    if genre == 0x70:
        return f"Lecteur identifie {h}"
    if genre == 0x72 and v:
        me, reste, textes = v[0], v[1:], []
        if me & 1:
            textes.append(f"erreur consigne {reste[:2].hex(' ')}"); reste = reste[2:]
        if me & 4:
            textes.append(f"erreur programme {reste[:3].hex(' ')}"); reste = reste[3:]
        if me & 8:
            textes.append(f"transmission {reste[:1].hex()}")
        return f"Etat {h} : " + (", ".join(textes) or "pas d'erreur") + (", carte" if me & 2 else ", sans carte")
    return {0x74: "Etat carte ", 0x76: "Reponse carte ", 0x78: "Donnees ", 0: "Texte "}.get(genre, f"Type {genre:02X} ") + h
