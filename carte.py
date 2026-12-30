"""Lecture et écriture des répertoires d'une carte Magis par des programmes chargés dans le LECAM.

Le code n'est présenté que par Carte.ecrit_image et Carte.ecrit_adn, une fois par appel, et jamais au dernier essai.
Format des fichiers : https://github.com/labbej27/minitel-magis-repertoire
Codes des instructions : relevés dans la ROM du Magis (table 0x5CC9).
"""
import lecam
from lecam import STOP

MF, DF, REPERTOIRE, ADN = 0x3F00, 0x7F10, 0x6F11, 0x6F3A
SELECT, GET_RESPONSE, READ_BINARY, READ_RECORD = 0xA4, 0xC0, 0xB0, 0xB2
VERIFY, UPDATE_BINARY, UPDATE_RECORD = 0x20, 0xD6, 0xDC
MORCEAU = 26            # 6 octets d'en-tête + 26 = 32, le maximum d'un SEND
BLOCS = 13              # par réponse : ils sont numérotés de 0 à 14, et il en faut un pour la fin
ENTETE = 6              # R09-R0E : adresse, longueur, ME1, ME2, MDC

# R90 = 00 : table d'état vide ; R07 = A0 : classe des cartes Magis (ROM 0x3548).
DEPART = bytes.fromhex("509000 5007A0")
REMISE = bytes.fromhex("0E 0F90")           # MHT puis MST


def ldr(registre, data):
    return bytes((0x50 | len(data) - 1, registre)) + data


def send(registre, n):
    return bytes((0x19, 0x40 | n - 1, registre))


def si(mode, saut, registre, valeur):
    """IF immédiat sur un octet : 0x90 égal, 0xB0 différent ; saut relatif au début de l'instruction."""
    return bytes((0x10, mode)) + (0x8000 | saut & 0x7FFF).to_bytes(2, "big") + bytes((registre, valeur))


def prog_selection(fichiers, remise=False):
    p = DEPART + (REMISE if remise else b"") + ldr(0x09, b"\0\0")
    for f in fichiers:
        p += ldr(0x0F, f.to_bytes(2, "big")) + bytes((0x0B, SELECT, 0x09, 2, 0x0F, 0x90))
    return p + send(0x09, ENTETE) + STOP


def _envoi(n):
    """En-tête et données en un seul SEND : le vrai lecteur répond en deux blocs s'il y en a deux."""
    assert 1 <= n <= MORCEAU
    return send(0x09, ENTETE + n) + STOP


def prog_lecture(ins, adresse, n, tout=False):
    """Un ordre sortant. Sauf `tout`, un bloc qui commence par FF (vide) n'est pas transmis : la ligne est lente."""
    plein = _envoi(n)
    if tout:
        return DEPART + ldr(0x09, adresse.to_bytes(2, "big")) + bytes((0x0A, ins, 0x09, n, 0x90)) + plein
    return (DEPART + ldr(0x09, adresse.to_bytes(2, "big")) + bytes((0x0A, ins, 0x09, n, 0x90))
            + si(0x90, 6 + len(plein), 0x0F, 0xFF) + plein + send(0x09, ENTETE) + STOP)


def prog_serie(adresse, blocs, n=MORCEAU, tout=False):
    """Lit `blocs` morceaux de suite, un SEND chacun, puis envoie l'en-tête seul pour dire que c'est fini.
    Sauf `tout`, s'arrête au premier qui commence par FF. Réservé aux réponses à 1200 bauds."""
    assert 1 <= blocs <= BLOCS and (adresse & 255) + blocs * n <= 255
    lire = bytes((0x0A, READ_BINARY, 0x09, n, 0x90))
    suite = send(0x09, ENTETE + n) + bytes((0x88, 0x0A, n))
    corps = lire + si(0xB0, 6 + (0 if tout else 6) + len(suite) + 6, 0x0C, 0x90)
    corps += b"" if tout else si(0x90, 6 + len(suite) + 6, 0x0F, 0xFF)
    corps += suite
    return (DEPART + ldr(0x09, adresse.to_bytes(2, "big")) + corps
            + si(0xB0, -len(corps), 0x0A, (adresse & 255) + blocs * n) + send(0x09, ENTETE) + STOP)


def prog_code(code):
    """Présente le code CHV1 puis l'efface des registres (même suite que la ROM en 0x5501)."""
    assert code.isdigit() and 4 <= len(code) <= 8
    return (DEPART + ldr(0x09, b"\0\x01") + ldr(0x0F, code.encode().ljust(8, b"\xff"))
            + bytes((0x0B, VERIFY, 0x09, 8, 0x0F, 0x90)) + ldr(0x0F, b"\xff" * 8) + send(0x09, ENTETE) + STOP)


def prog_ecriture(adresse, data, ins=UPDATE_BINARY):
    """adresse : P1 P2, donc le décalage, ou (numéro de fiche, 04) pour UPDATE RECORD."""
    assert 1 <= len(data) <= MORCEAU                        # 29 au plus par ordre entrant (STUCAM p. 121)
    p = DEPART + ldr(0x09, adresse.to_bytes(2, "big"))
    for i in range(0, len(data), 16):
        p += ldr(0x0F + i, data[i:i + 16])
    return p + bytes((0x0B, ins, 0x09, len(data), 0x0F, 0x90)) + send(0x09, ENTETE) + STOP


def prog_fiches(premiere, derniere, n):
    """Toutes les fiches non vides de `premiere` à `derniere`, un SEND chacune, puis l'en-tête seul."""
    assert 1 <= premiere <= derniere < 255 and derniere - premiere < BLOCS
    lire = bytes((0x0A, READ_RECORD, 0x09, n, 0x90))
    plein, suivante = send(0x09, ENTETE + n), b"\x88\x09\x01"
    corps = (lire + si(0xB0, 18 + len(plein) + len(suivante) + 6, 0x0C, 0x90) + si(0xB0, 12, 0x0F, 0xFF)
             + si(0x90, 6 + len(plein), 0x0F + n - 14, 0xFF) + plein + suivante)
    return (DEPART + ldr(0x09, bytes((premiere, 4))) + corps + si(0xB0, -len(corps), 0x09, derniere + 1)
            + send(0x09, ENTETE) + STOP)


def prog_fiche(premiere, derniere, n):
    """Lit la première fiche non vide à partir de `premiere` (fichier à enregistrements).

    Vide : ni nom (premier octet FF) ni numéro (octet de longueur FF)."""
    assert 1 <= premiere <= derniere < 255
    lire = bytes((0x0A, READ_RECORD, 0x09, n, 0x90))
    plein = _envoi(n)
    suivante = b"\x88\x09\x01"                              # ADD immédiat : R09 + 1
    nomme = si(0xB0, 12, 0x0F, 0xFF)                        # vers `plein`
    vide = si(0x90, 6 + len(plein), 0x0F + n - 14, 0xFF)    # vers `suivante`
    erreur = si(0xB0, 18 + len(plein) + len(suivante) + 6, 0x0C, 0x90)
    corps = lire + erreur + nomme + vide + plein + suivante
    return (DEPART + ldr(0x09, bytes((premiere, 4))) + corps + si(0xB0, -len(corps), 0x09, derniere + 1)
            + send(0x09, ENTETE) + STOP)


class Refus(Exception):
    """Message court, à afficher sur le Minitel."""


class CodeRefuse(Refus):
    def __init__(self, reste):
        super().__init__(f"Code refuse, reste {reste} essai(s).")
        self.reste = reste


class CodeADemander(Refus):
    """Il ne reste que 2 essais : le code par défaut n'est pas présenté d'office."""


class Interrompue(Refus):
    """L'écriture a commencé et ne s'est pas terminée correctement."""


class Carte:
    """executer(programme, quoi, unique) -> liste de (type, valeur) du lecteur, ou None."""

    def __init__(self, executer, avance=None, serie=None):
        """serie(programme, quoi) -> comme executer, pour une réponse en plusieurs blocs ; None sur une ligne lente."""
        self.executer, self.avance, self.serie = executer, avance, serie

    async def _blocs(self, programme, quoi):
        """[(adresse, données)] puis l'adresse de fin, ou None s'il faut lire morceau par morceau."""
        r = await self.serie(programme, quoi) if self.serie else None
        blocs = [v for g, v in r or [] if g == 0x78]
        if not r or len(blocs) != len(r) or len(blocs[-1]) != ENTETE or any(
                len(v) < ENTETE or v[3:6] != b"\x90\0\0" for v in blocs) or any(len(v) == ENTETE for v in blocs[:-1]):
            self.serie = None               # la suite de l'appel se fait morceau par morceau
            return None
        return [(int.from_bytes(v[:2], "big"), v[ENTETE:]) for v in blocs[:-1]], int.from_bytes(blocs[-1][:2], "big")

    async def zone(self, i, fin, tout=False):
        """Octets de i à fin lus en une seule réponse : autant de morceaux entiers que possible, ou None."""
        blocs = min(BLOCS, (fin - i) // MORCEAU, (255 - (i & 255)) // MORCEAU)
        if not self.serie or blocs < 2:
            return None
        r = await self._blocs(prog_serie(i, blocs, tout=tout), f"lecture {i} et suite")
        if r is None:
            return None
        lus, bout = r
        if [a for a, _ in lus] != list(range(i, i + len(lus) * MORCEAU, MORCEAU)) or bout != i + len(lus) * MORCEAU \
                or any(len(d) != MORCEAU for _, d in lus) or tout and len(lus) != blocs:
            return None
        return b"".join(d for _, d in lus)

    async def ordre(self, programme, quoi, adresse=None, unique=False):
        r = await self.executer(programme, quoi, unique)
        if r is None:
            raise Refus("Le lecteur ne repond plus.")
        d = b"".join(v for g, v in r if g == 0x78)
        if len(d) < ENTETE:
            raise Refus(next((lecam.explique(g, v) for g, v in r if g == 0x72), "Reponse sans donnees."))
        if adresse is not None and int.from_bytes(d[:2], "big") != adresse:
            raise Refus(f"Adresse {d[:2].hex()} au lieu de {adresse:04x}.")
        return d[:2], d[3], d[4], d[5], d[ENTETE:]

    async def selectionne(self, *fichiers):
        for remise in (False, True):
            _, me1, me2, mdc, _ = await self.ordre(prog_selection(fichiers, remise), "sélection", 0)
            if not mdc:
                break
        if mdc:
            raise Refus(f"Carte muette ou absente (MDC {mdc:02X}).")
        if me1 == 0x94 and fichiers[-1] == ADN:
            raise Refus("Cette carte n'a pas de 2e repertoire.")
        if me1 != 0x9F:
            raise Refus(f"Fichier {fichiers[-1]:04X} refuse : {me1:02X} {me2:02X}.")
        return me2

    async def lit(self, ins, adresse, n, quoi, tout=False):
        _, me1, me2, mdc, d = await self.ordre(prog_lecture(ins, adresse, n, tout), quoi, adresse)
        if mdc or (me1, me2) != (0x90, 0):
            raise Refus(f"Lecture refusee : {me1:02X} {me2:02X} (MDC {mdc:02X}).")
        if len(d) != n and (d or tout):
            raise Refus(f"{len(d)} octets recus au lieu de {n}.")
        return d or None

    async def _infos(self, fichier):
        n = await self.selectionne(MF, DF, fichier)
        infos = await self.lit(GET_RESPONSE, 0, min(n, MORCEAU), "taille du fichier")
        if not infos or len(infos) < 4:
            raise Refus("Taille du fichier inconnue.")
        return infos

    async def repertoire(self):
        """(octets lus, taille). S'arrête au remplissage FF."""
        taille = await self.ouvre_repertoire()
        data = b""
        while len(data) < taille:
            if self.avance:
                self.avance(f"Lecture : {len(data)} octets sur {taille}")
            z = await self.zone(len(data), taille)
            if z:
                data += z
                if fin_repertoire(data) is not None:
                    break
                continue
            n = min(MORCEAU, taille - len(data))
            d = await self.lit(READ_BINARY, len(data), n, f"lecture {len(data)}")
            if d is None:
                break
            data += d
            if fin_repertoire(data) is not None:
                break
        return data, taille

    async def ouvre_repertoire(self):
        """Sélectionne 6F11 et rend sa taille."""
        return int.from_bytes((await self._infos(REPERTOIRE))[2:4], "big")

    async def essais_restants(self):
        """Essais de code restants, sans en consommer (octet 18 de la réponse du MF)."""
        n = await self.selectionne(MF)
        infos = await self.lit(GET_RESPONSE, 0, min(n, MORCEAU), "essais restants", tout=True)
        if len(infos) < 19 or infos[4:6] != b"\x3f\x00" or infos[18] & 0xF0 != 0x80 or infos[18] & 15 > 3:
            raise Refus("Nombre d'essais du code illisible.")
        return infos[18] & 15

    async def _presente(self, code):
        _, me1, me2, mdc, _ = await self.ordre(prog_code(code), "présentation du code", 1, unique=True)
        if not mdc and (me1, me2) == (0x90, 0):
            return
        if (me1, me2) == (0x98, 0x40):
            raise Refus("Carte bloquee : plus d'essai.")
        if (me1, me2) == (0x98, 0x04):
            raise CodeRefuse(await self.essais_restants())
        raise Refus(f"Code non verifie : {me1:02X} {me2:02X} (MDC {mdc:02X}).")

    async def _ecrit(self, adresse, data, ins=UPDATE_BINARY):
        for essai in range(3):                  # réécrire les mêmes octets est sans danger
            try:
                _, me1, me2, mdc, _ = await self.ordre(prog_ecriture(adresse, data, ins), f"écriture {adresse:04x}", adresse)
                break
            except Refus:
                if essai == 2:
                    raise
        if mdc or not (me1 == 0x90 and me2 == 0 or me1 == 0x92 and me2 < 0x10):
            raise Refus(f"Ecriture refusee : {me1:02X} {me2:02X} (MDC {mdc:02X}).")

    def _dit(self, texte):
        if self.avance:
            self.avance(texte)

    async def relit(self, i, taille):
        """Le bloc de MORCEAU octets qui commence en i, toujours en entier."""
        return await self.lit(READ_BINARY, i, min(MORCEAU, taille - i), f"relecture {i}", tout=True)

    async def _sur(self, fichier, lire, *args):
        """Relecture après écriture. Si la carte a redémarré (faux contact), le fichier n'est plus
        sélectionné : on le resélectionne une fois. Lire ne demande pas le code."""
        try:
            return await lire(*args)
        except Refus:
            await self.selectionne(MF, DF, fichier)
            return await lire(*args)

    async def _autorise(self, d_office):
        """Refuse de continuer si le code à présenter pourrait être le dernier."""
        self._dit("Verification de la carte...")
        reste = await self.essais_restants()
        if reste < 2:
            raise Refus(f"Reste {reste} essai de code : j'arrete.")
        if reste < 3 and d_office:
            raise CodeADemander("Il ne reste que 2 essais de code.")

    async def ecrit_image(self, avant, connus, cible, code, d_office=False, pret=None):
        """Fait passer 6F11 de `avant` à `cible` (images entières ; `connus` octets de `avant` ont
        été réellement lus, le reste est supposé FF). d_office : code 0000 non tapé.
        pret() est appelé une fois le code accepté, juste avant la première écriture."""
        await self._autorise(d_office)
        taille = await self.ouvre_repertoire()
        if not taille == len(avant) == len(cible):
            raise Refus("Ce n'est plus la meme carte.")
        # Même carte ? Premier bloc, dernier bloc lu, et tout bloc à modifier jamais lu en entier.
        a_voir = {0, max(connus - 1, 0) // MORCEAU}
        a_voir |= {a // MORCEAU for a in range(connus, taille) if avant[a] != cible[a]}
        for b in sorted(a_voir):
            i = b * MORCEAU
            if await self.relit(i, taille) != avant[i:i + MORCEAU]:
                raise Refus("La carte a change : relisez-la.")
        self._dit("Presentation du code...")
        await self._presente(code)
        if pret:
            pret()
        try:
            morceaux = differences(avant, cible)
            for n, (i, d) in enumerate(morceaux, 1):
                self._dit(f"Ecriture {n} sur {len(morceaux)}")
                await self._ecrit(i, d)
            fin = max(fin_utile(avant), fin_utile(cible))
            i = 0
            while i < fin:
                self._dit(f"Relecture : {i} octets sur {fin}")
                z = await self.zone(i, taille if taille - i < 2 * MORCEAU else min(taille, i + -(-(fin - i) // MORCEAU) * MORCEAU), tout=True)
                if z and z == cible[i:i + len(z)]:
                    i += len(z)
                    continue
                voulu, ici = cible[i:i + MORCEAU], i
                i += MORCEAU
                if await self._sur(REPERTOIRE, self.relit, ici, taille) != voulu:
                    await self._ecrit(ici, voulu)
                    if await self.relit(ici, taille) != voulu:
                        raise Refus(f"Octets {ici} differents.")
        except Refus as e:
            raise Interrompue(str(e)) from None

    async def ouvre_adn(self):
        """Sélectionne 6F3A et rend (nombre de fiches, longueur d'une fiche)."""
        infos = await self._infos(ADN)
        n = infos[14] if len(infos) > 14 else 0
        if not 14 < n <= MORCEAU:
            raise Refus(f"Fiches de {n} octets non gerees.")
        return min(int.from_bytes(infos[2:4], "big") // n, 254), n

    async def adn(self):
        """(image du fichier, longueur d'une fiche)."""
        nombre, n = await self.ouvre_adn()
        image, i = bytearray(b"\xff" * nombre * n), 1
        while i <= nombre:
            self._dit(f"Lecture : fiche {i} sur {nombre}")
            fin = min(nombre, i + BLOCS - 1)
            r = await self._blocs(prog_fiches(i, fin, n), f"fiches {i} a {fin}") if self.serie else None
            if r and r[1] == (fin + 1) << 8 | 4 and [a for a, _ in r[0]] == sorted({a for a, _ in r[0]}) and all(a & 255 == 4 and i <= a >> 8 <= fin and len(d) == n for a, d in r[0]):
                for a, d in r[0]:
                    image[((a >> 8) - 1) * n:(a >> 8) * n] = d
                i = fin + 1
                continue
            ad, me1, me2, mdc, d = await self.ordre(prog_fiche(i, nombre, n), f"fiche {i}")
            if mdc or (me1, me2) != (0x90, 0):
                raise Refus(f"Fiche {ad[0]} refusee : {me1:02X} {me2:02X} (MDC {mdc:02X}).")
            if ad[1] != 4 or not i <= ad[0] <= nombre + 1 or len(d) not in (0, n) or d and ad[0] > nombre:
                raise Refus("Reponse incoherente du lecteur.")
            if not d:
                if ad[0] != nombre + 1:
                    raise Refus("Reponse incoherente du lecteur.")
                break
            image[(ad[0] - 1) * n:ad[0] * n] = d
            i = ad[0] + 1
        return bytes(image), n

    async def relit_fiche(self, rang, n):
        return await self.lit(READ_RECORD, rang << 8 | 4, n, f"relecture fiche {rang}", tout=True)

    async def ecrit_adn(self, avant, cible, n, code, d_office=False, pret=None):
        """Comme ecrit_image, pour 6F3A : seules les fiches qui changent sont écrites et relues."""
        await self._autorise(d_office)
        if await self.ouvre_adn() != (len(avant) // n, n) or len(avant) != len(cible):
            raise Refus("Ce n'est plus la meme carte.")
        a, c = tranches(avant, n), tranches(cible, n)
        changees = [r for r in a if a[r] != c[r]]
        # Même carte ? Les fiches à changer, et la première qui ne change pas.
        temoin = [r for r in a if a[r] == c[r] and fin_utile(a[r])][:1]
        for r in sorted(changees + temoin):
            if await self.relit_fiche(r, n) != a[r]:
                raise Refus("La carte a change : relisez-la.")
        self._dit("Presentation du code...")
        await self._presente(code)
        if pret:
            pret()
        try:
            for i, r in enumerate(changees, 1):
                self._dit(f"Ecriture : fiche {i} sur {len(changees)}")
                await self._ecrit(r << 8 | 4, c[r], UPDATE_RECORD)
            for i, r in enumerate(changees, 1):
                self._dit(f"Relecture : fiche {i} sur {len(changees)}")
                if await self._sur(ADN, self.relit_fiche, r, n) != c[r]:
                    await self._ecrit(r << 8 | 4, c[r], UPDATE_RECORD)
                    if await self.relit_fiche(r, n) != c[r]:
                        raise Refus(f"Fiche {r} differente.")
        except Refus as e:
            raise Interrompue(str(e)) from None


def tranches(image, n):
    """{numéro de fiche: octets} d'un fichier à enregistrements."""
    return {i // n + 1: image[i:i + n] for i in range(0, len(image), n)}


def differences(avant, apres):
    """Morceaux (adresse, octets) à écrire, bornés aux octets qui changent."""
    r = []
    for i in range(0, len(avant), MORCEAU):
        d = [a for a in range(i, min(i + MORCEAU, len(avant))) if avant[a] != apres[a]]
        if d:
            r.append((d[0], apres[d[0]:d[-1] + 1]))
    return r


def fin_utile(image):
    return len(image.rstrip(b"\xff"))


class Fiche:
    """nom, numero : texte ; attribut et suite (champs après le numéro) sont gardés tels quels."""

    def __init__(self, nom, numero, attribut=0, suite=b"", brut=None):
        self.nom, self.numero, self.attribut, self.suite = nom, numero, attribut, suite
        if brut is None:
            n = nom.encode("ascii")
            b = bytes.fromhex(numero + "F" * (len(numero) % 2))
            brut = bytes((5, len(n) + 1, attribut)) + n + bytes((1, len(b))) + b + suite
        self.brut = brut


def fiches(image):
    """Les fiches d'une image de 6F11, ou None si on ne sait pas la reconstruire à l'identique."""
    r, i, fin = [], 0, fin_utile(image)
    while i < fin:
        champs, debut = [], i
        while i < fin and (not champs or image[i] in (1, 2)):
            if i + 1 >= fin or i + 2 + image[i + 1] > fin:
                return None
            champs.append((image[i], image[i + 2:i + 2 + image[i + 1]]))
            i += 2 + image[i + 1]
        if champs[0][0] != 5 or not champs[0][1] or [g for g, _ in champs[1:]] not in ([], [1], [2], [1, 2]):
            return None
        suite = b"".join(bytes((g, len(v))) + v for g, v in champs[1:] if g == 2)
        numero = "".join(v.hex().upper() for g, v in champs if g == 1).rstrip("F")
        r.append(Fiche(champs[0][1][1:].decode("latin1"), numero, champs[0][1][0], suite, image[debut:i]))
    return r


def fin_repertoire(data):
    """Position du premier octet FF en tête de fiche, ou None si elle n'est pas encore lue."""
    i = 0
    while i < len(data):
        if data[i] not in (1, 2, 5):
            return i
        if i + 1 >= len(data):
            return None
        i += 2 + data[i + 1]
    return None


def decode_repertoire(data):
    fiches, i = [], 0
    while i + 1 < len(data) and data[i] in (1, 2, 5):
        genre, v = data[i], data[i + 2:i + 2 + data[i + 1]]
        if genre == 5:
            fiches.append([v[1:].decode("latin1"), "", ""])
        elif fiches:
            fiches[-1][genre] = v.hex().upper().replace("F", "") if genre == 1 else v.decode("latin1")
        i += 2 + data[i + 1]
    return [tuple(f) for f in fiches]


class FicheAdn:
    """Fiche de 6F3A : nom, longueur, TON, numéro en quartets inversés (10 octets), CCP, EXT1."""

    def __init__(self, rang, brut):
        self.rang, self.brut = rang, brut
        long = brut[-14]
        self.nom = brut[:-14].rstrip(b"\xff").rstrip().decode("latin1")
        chiffres = "".join(f"{b & 15:X}{b >> 4:X}" for b in brut[-12:-2][:min(max(long - 1, 0), 10)])
        self.numero = "" if long in (0, 0xFF) else chiffres.split("F")[0]
        # EXT1 : la suite du numéro est dans un autre fichier.
        self.modifiable = brut[-1] == 0xFF and (long <= 11 or long == 0xFF)
        self.lisible = 1 < long <= 11 or long == 0xFF

    @classmethod
    def neuve(cls, rang, nom, numero, n, ancienne=None):
        """TON 80 comme sur les fiches relevées, ou celui de l'ancienne fiche."""
        b = bytes.fromhex(numero + "F" * (len(numero) % 2))
        ton = ancienne.brut[-13] if ancienne and ancienne.brut[-14] not in (0, 0xFF) else 0x80
        fin = ancienne.brut[-2:] if ancienne else b"\xff\xff"
        return cls(rang, nom.encode("ascii").ljust(n - 14, b"\xff") + bytes((len(b) + 1, ton))
                   + bytes(x >> 4 | x << 4 & 0xF0 for x in b).ljust(10, b"\xff") + fin)


def fiches_adn(image, n):
    return [FicheAdn(r, d) for r, d in tranches(image, n).items() if fin_utile(d)]
