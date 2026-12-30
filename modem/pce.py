"""Procédure de correction d'erreurs du Minitel (PCE), pour les caractères émis à 1200 bauds. STUM 1B, partie 1, chapitre 5.

Blocs de 17 octets : 15 de données complétés par des NUL, un CRC, un NUL. Le Minitel redemande un bloc faux
par NACK et son numéro ; on reprend à ce bloc, après SYN SYN numéro.
"""
import v23

DLE, NACK, SYN = 0x10, 0x15, 0x16
MARCHE, ACCORD = b"\x1b\x3a\x69\x44", b"\x1b\x3a\x73"     # PRO2 START PROCEDURE ; PRO2 REP STATUS FONCTIONNEMENT, puis l'octet


def crc(d):
    """Reste de la division par x7 + x3 + 1, parité des caractères comprise."""
    c = 0
    for b in d:
        c ^= v23.pair(b)
        for _ in range(8):
            c = (c << 1 ^ 0x12) & 0xFF if c & 0x80 else c << 1
    return c >> 1


def bloc(texte):
    """Retire de texte (bytearray) de quoi faire un bloc, et le rend avec les octets de texte employés."""
    d, k = bytearray(), 0
    while k < len(texte):
        o = texte[k] & 127
        s = bytes((DLE, o)) if o in (0, DLE, NACK, SYN) else bytes((o,))
        if len(d) + len(s) > 15:
            break
        d += s
        k += 1
    pris = bytes(texte[:k])
    del texte[:k]
    d = bytes(d).ljust(15, b"\0")
    return d + bytes((crc(d), 0)), pris


class Emetteur:
    """Numérotation et répétition des blocs."""

    def __init__(self):
        self.repetes = self.emis = 0
        self.debut()

    def debut(self):
        """Au départ, et à chaque retour du modem à 1200/75 : le Minitel repart du bloc 0."""
        self.blocs, self.suivant, self.synchro = [], 0, False

    @property
    def en_attente(self):
        return self.suivant < len(self.blocs)

    def ajoute(self, b):
        self.blocs.append(b)

    def donne(self):
        """Octets du prochain bloc."""
        o = bytes((SYN, SYN, 0x40 | self.suivant & 15)) if self.synchro else b""
        self.synchro = False
        o += self.blocs[self.suivant]
        self.suivant += 1
        self.emis += 1
        return o

    def redemande(self, x, coupe):
        """NACK et x reçus. coupe : le dernier bloc donné n'était pas fini d'émettre."""
        n = next((k for k in range(self.suivant - 1, max(-1, self.suivant - 16), -1) if k & 15 == x & 15), None)
        if x & 0x70 != 0x40 or n is None:                 # demande abîmée : on reprend là où on s'est arrêté
            n = self.suivant - 1 if coupe and self.suivant else self.suivant
        self.repetes += self.suivant - n
        self.suivant, self.synchro = n, True


class Recepteur:
    """Le côté du Minitel, pour les essais. repond : envoie des octets au serveur."""

    def __init__(self, repond):
        self.repond, self.actif, self.demandes = repond, False, 0
        self.debut()

    def debut(self):
        self.n, self.b, self.cherche, self.vus, self.attente = 0, bytearray(), False, b"", 0

    def _redemande(self):
        self.cherche, self.b, self.vus, self.attente = True, bytearray(), b"", 0
        self.demandes += 1
        self.repond(bytes((NACK, 0x40 | self.n & 15)))

    def horloge(self, ms):
        """La demande est renouvelée toutes les 1120 ms."""
        self.attente += ms
        if self.cherche and self.attente >= 1120:
            self._redemande()

    def recoit(self, d):
        """Octets avec parité -> octets utiles."""
        r = bytearray()
        for c in d:
            if self.cherche:
                self.vus = (self.vus + bytes((c,)))[-3:]
                if self.vus == bytes(map(v23.pair, (SYN, SYN, 0x40 | self.n & 15))):
                    self.cherche = False
                continue
            if not self.b and not c:
                continue
            self.b.append(c)
            if len(self.b) < 17:
                continue
            b = bytes(x & 127 for x in self.b)
            if any(x != v23.pair(x) for x in self.b) or b[16] or b[15] != crc(b[:15]):
                self._redemande()
                continue
            self.b, self.n = bytearray(), self.n + 1
            echappe = False
            for x in b[:15]:
                if echappe or x not in (0, DLE):
                    r.append(x)
                    echappe = False
                else:
                    echappe = x == DLE
        return bytes(r)
