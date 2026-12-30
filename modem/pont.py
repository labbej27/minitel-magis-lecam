"""Modem V23 de serveur qui sait se retourner : 1200/75 bauds, puis 75/1200 le temps d'une réponse du lecteur.

STUM 1B, « Retournement du modem », et STUCAM p. 85 à 87. Ici, « standard » : on émet à 1200 et on
reçoit à 75 ; « retourné » : l'inverse. Le Minitel coupe si aucune porteuse ne lui arrive en 440 ms.
"""
import array
import math
import os
import struct

import pce
import v23

MS = 8
RET1 = b"\x1b\x39\x6c"                            # PRO1 RET1 : Minitel, retourne-toi
DEMANDE, INVERSE, FAIT = 0x4C, 0x4D, 0x51         # après 13 : SEP du Minitel
FIN_BLOC, REDEMANDE = b"\x1f\x3c\x28\r", b"\x1f\x3c\x2a"     # puis 6n et CR
TRAME = 20 * MS
TRACE = os.environ.get("TRACE")


def niveaux(pcm):
    """Amplitude efficace autour de 390-450 Hz, puis de 1300-2100 Hz."""
    a, b, c, d, _ = v23.niveaux(pcm, 390, 450, 1300, 2100)
    return max(a, b), max(c, d)


class Filtre:
    """Retire l'écho de notre porteuse à 390 Hz avant de lire le 1200 bauds."""
    def __init__(self, f=390, r=.8):
        c = 2 * math.cos(2 * math.pi * f / 8000)
        self.c, self.a, self.b, self.e = c, r * c, r * r, (0.0,) * 4

    def __call__(self, pcm):
        c, a, b, (x1, x2, y1, y2) = self.c, self.a, self.b, self.e
        o = array.array("h", pcm)
        for i, x in enumerate(o):
            y = x - c * x1 + x2 + a * y1 - b * y2
            x2, x1, y2, y1 = x1, x, y1, y
            o[i] = max(-32768, min(32767, int(y)))
        self.e = (x1, x2, y1, y2)
        return o.tobytes()


class Pont:
    """tic(pcm) -> pcm, à chaque trame de 20 ms. lit() : octets pour le service ; ecrit(d) : octets pour le Minitel."""

    def __init__(self, note=print, retourne=True, dbm=-22.0, long_=330, correction=True):
        self.m, self.note, self.permis, self.long_ = v23.Modem(dbm), note, retourne, long_
        self.t = 0                                # échantillons depuis le décroché
        self.etat, self.depuis = "accueil", 0
        self.recus, self.file, self.dernier = bytearray(), bytearray(), 0
        self.sep = self.deja = self.fini = False  # sep : 13 reçu ; déjà : un retournement a réussi
        self.acquitte = False
        self.arme = 0                             # une réponse du lecteur est attendue
        self.base75 = self.base1200 = 0.0         # niveaux habituels à l'état standard
        self.vu = self.absent = self.perdu = 0
        self.delai = None                         # aller-retour mesuré au premier retournement (ms)
        self.queue, self.faits, self.rates, self.octets75, self.octets1200 = b"", 0, 0, 0, 0
        self.fin_bloc = False
        self.pce, self.corrige = pce.Emetteur(), False       # corrige : le Minitel a mis en route la correction d'erreurs
        self.demandes = 5 if correction else 0               # ordres de mise en route qu'on peut encore envoyer
        self.attend_pce, self.accord = None, b""             # instant du dernier ordre sans réponse
        self.nack = self.dle = False
        self.repos, self.nuls = 0, 0                         # silence depuis le dernier bloc

    def ferme(self):
        self.m.ferme()

    @property
    def connecte(self):
        return self.etat not in ("accueil", "fini")

    def ms(self):
        return (self.t - self.depuis) / MS

    def passe(self, etat):
        if TRACE: self.note(f"[{etat}]")
        self.etat, self.depuis, self.vu, self.absent = etat, self.t, 0, 0

    def lit(self):
        d, self.recus = bytes(self.recus), bytearray()
        return d

    def ecrit(self, d):
        self.file += d

    # --- son
    def tic(self, pcm):
        self.t += TRAME
        bas, haut = niveaux(pcm)
        return getattr(self, "_" + self.etat)(pcm, bas, haut)

    def _fini(self, pcm, bas, haut):
        return bytes(2 * TRAME)

    def _accueil(self, pcm, bas, haut):
        """Silence, 2100 Hz, puis 1300 Hz jusqu'à la réponse du Minitel (390 Hz)."""
        t = self.t / MS
        if t <= 4000:
            if t <= 1000 or t > 3920:
                return bytes(2 * TRAME)
            return ton(2100, self.t, TRAME)
        if not self.vu and not self.absent:
            self.m.regle(1); self.absent = 1
        self.vu = self.vu + 20 if bas > 60 and bas > .15 * haut else 0
        if self.vu >= 800:
            self.base75, self.base1200 = bas, haut
            self.note(f"Minitel connecté, niveau {bas:.0f}, écho {haut:.0f}")
            self.passe("standard")
        elif t > 60000:
            self.note("personne n'a appuyé sur Connexion/Fin"); self.passe("fini")
        self.m.recoit(pcm)
        return self.m.son(TRAME)

    def _porteuse(self, presente):
        """Raccroche si le Minitel n'émet plus rien."""
        self.perdu = 0 if presente else self.perdu + 20
        if self.perdu >= 1500:
            self.note("plus de porteuse : le Minitel a raccroché"); self.passe("fini")

    def _standard(self, pcm, bas, haut):
        present = bas > .35 * self.base75
        self._porteuse(present)
        if self.etat == "fini":
            return bytes(2 * TRAME)
        if present and bas > haut:
            self.base75 += (bas - self.base75) / 50
        self._octets(self.m.recoit(pcm))
        self._emet()
        vide = not self.m.reste() and not self.pce.en_attente
        if self.arme == -1 and vide:
            self.arme = self.t
            if self.delai > self.long_ and not self.corrige:     # ligne trop lente pour attendre de le voir : on prend les devants
                self.passe("vide")
        elif self.arme > 0:
            self.absent = 0 if present else self.absent + 20
            if self.absent >= 60:
                return self._bascule()
            if self.t - self.arme > 12000 * MS:
                self.arme = 0
        return self.m.son(TRAME)

    def _attend_retourne(self, pcm, bas, haut):
        """Premier retournement : on garde notre porteuse tant que celle du Minitel n'a pas disparu.
        S'il n'a pas compris RET1, on le lui renvoie, et l'appel continue."""
        present = bas > .35 * self.base75
        if present:
            self._octets(self.m.recoit(pcm))
            self._emet()
        self.absent = 0 if present else self.absent + 20
        if self.absent >= 60:
            return self._bascule()
        if self.ms() > 900:
            if self.essais == 3:
                self.rates += 1; self.note("le Minitel n'a pas compris l'ordre de se retourner : on reste à 1200/75")
                self.passe("standard")
            else:
                self.essais += 1; self.note(f"le Minitel ne se retourne pas : ordre envoyé {self.essais} fois")
                self._ordre(); self.depuis = self.t
        return self.m.son(TRAME)

    def _vide(self, pcm, bas, haut):
        """Le dernier caractère finit de partir, puis on se retourne."""
        self._octets(self.m.recoit(pcm))
        if self.pce.en_attente:                   # un bloc est redemandé : trop tôt
            self.arme = -1; self.passe("standard")
            return self.m.son(TRAME)
        if self.m.reste() or self.ms() < 40:
            if self.m.reste():
                self.depuis = self.t
            return self.m.son(TRAME)
        return self._bascule()

    def _bascule(self):
        self.arme, self.sep, self.fin_bloc = 0, False, False
        self.pce.debut(); self.m.vide(); self.nack = self.dle = False      # le Minitel repartira du bloc 0
        self.m.regle(0); self.filtre = Filtre(); self.passe("vers_retourne")
        return self.m.son(TRAME)

    def _vers_retourne(self, pcm, bas, haut):
        self.vu = self.vu + 20 if haut > 60 else 0           # peut-être la fin de notre écho : sans conséquence
        self.m.recoit(pcm) if self.vu < 40 else None
        if self.vu >= 40:
            self.debut_retourne = self.depuis
            self.passe("retourne"); self.dernier, self.acquitte, self.avant = self.t, False, b""
        elif self.ms() > 1500:
            self.rates += 1; self.note("retournement sans réponse : retour à 1200/75")
            self._reprend()
        return self.m.son(TRAME)

    def _retourne(self, pcm, bas, haut):
        self._porteuse(haut > 60)
        if self.etat == "fini":
            return bytes(2 * TRAME)
        if not self.acquitte and self.perdu >= 700:
            self.rates += 1; self.note("le Minitel ne s'est pas retourné : retour à 1200/75")
            self._reprend(); return self.m.son(TRAME)
        d = self.m.recoit(self.filtre(pcm))
        if d:
            self.dernier = self.t
        if self._octets(d, True) or self.t - self.dernier > (400 if self.fin_bloc else 6000) * MS:
            self._reprend()
        return self.m.son(TRAME)

    def _reprend(self):
        self.sep = False
        self.m.regle(1); self.passe("vers_standard")

    def _vers_standard(self, pcm, bas, haut):
        """Rien à émettre avant que le Minitel ait fini : il perdrait les premiers caractères."""
        n = self.faits
        self.vu = self.vu + 20 if bas > .5 * self.base75 else 0
        ok = self._octets(self.m.recoit(pcm))
        if ok or self.vu >= 700 or self.ms() > 2500:
            if not ok and self.vu < 700:
                self.note("retour à 1200/75 non confirmé")
            self.passe("standard"); self.perdu = 0
        return self.m.son(TRAME)

    # --- émission à 1200 bauds
    def _emet(self):
        """Garde peu d'avance dans le modem : une répétition doit pouvoir passer devant."""
        if self.etat == "standard" and self.attend_pce is None and self.demandes and not self.corrige:
            self.demandes -= 1; self.attend_pce = self.t; self.m.ecrit(pce.MARCHE)
        elif self.attend_pce is not None and self.t - self.attend_pce > 1400 * MS:
            self.attend_pce = None
            if not self.demandes:
                self.note("le Minitel n'a pas mis en route la correction d'erreurs : on continue sans elle")
        if self.attend_pce is not None:
            return
        while self.m.reste() <= 3:
            if self.pce.en_attente:
                self.m.ecrit(self.pce.donne()); self.repos = self.nuls = 0
            elif self.file and not self.arme and self.etat == "standard":
                # une consigne du lecteur termine toujours un bloc
                n = next((i for i in range(4, len(self.file) + 1) if self._attend_reponse(self.file[:i])), len(self.file))
                texte = self.file[:n]
                if self.corrige:
                    b, pris = pce.bloc(texte); self.pce.ajoute(b)
                else:
                    pris = bytes(texte[:15]); self.m.ecrit(pris)
                del self.file[:len(pris)]
                self.queue = (self.queue + pris)[-8:]
                if self.deja and self._attend_reponse(self.queue):
                    self.arme, self.absent = -1, 0    # le lecteur va retourner le modem de lui-même
            else:
                break
        if self.corrige and not self.m.reste():
            # Un NUL après 134 ms de silence : si un caractère s'est perdu, il finit le dernier bloc.
            self.repos += 20
            if self.repos >= 134 and self.nuls < 40:
                self.m.ecrit(b"\0"); self.repos = 0; self.nuls += 1

    @staticmethod
    def _attend_reponse(d):
        return d.endswith(FIN_BLOC) or d[-5:-2] == REDEMANDE and d.endswith(b"\r")

    def _ordre(self):
        """PRO1 RET1, dans un bloc à lui seul si la correction d'erreurs est en route."""
        if self.corrige:
            self.pce.ajoute(pce.bloc(bytearray(RET1))[0])
        else:
            self.m.ecrit(RET1)

    def _controle(self, c):
        """Octet reçu à 75 bauds, avec sa parité. Vrai s'il ne concerne que la correction d'erreurs."""
        o = c & 127
        if self.attend_pce is not None:
            if len(self.accord) == 3:             # octet d'état : le bit 2 dit si elle est en route
                self.accord = b""
                if o & 4:
                    self._corrige()
                return True
            self.accord = self.accord + bytes((o,)) if pce.ACCORD.startswith(self.accord + bytes((o,))) else b""
            if self.nack:
                self.nack = False
                if o == 0x40:                     # l'accord s'est perdu, mais le Minitel attend le bloc 0
                    self._corrige(); self.pce.synchro = True
                return True
            self.nack = c == v23.pair(pce.NACK)
            return bool(self.accord) or self.nack
        if not self.corrige:
            return False
        if self.nack:
            self.nack = False
            self.pce.redemande(o if c == v23.pair(o) else 0, self.coupe)
            return True
        if self.dle:
            self.dle = False
            return False
        if c == v23.pair(pce.NACK):
            self.nack, self.coupe = True, self.m.reste() > 0
            self.m.vide()
            return True
        self.dle = c == v23.pair(pce.DLE)
        return self.dle

    def _corrige(self):
        self.corrige, self.attend_pce = True, None
        self.note("correction d'erreurs en route")

    # --- octets
    def _octets(self, d, rapide=False):
        """Range les octets reçus sans les SEP du retournement. Vrai si la bascule attendue est signalée."""
        signal = False
        if rapide: self.octets1200 += len(d)
        else: self.octets75 += len(d)
        for c in d:
            if not rapide and self._controle(c):
                continue
            c &= 127
            if rapide and not self.acquitte and not (self.sep and c == FAIT):
                # Encore l'écho de notre message : on attend 13 51, ou un bloc du lecteur (1F 3C 5x ou 7x).
                self.sep = c == 0x13
                self.avant = (self.avant + bytes((c,)))[-3:]
                if self.avant[:2] == b"\x1f\x3c" and len(self.avant) == 3 and c & 0x50 == 0x50:
                    self.acquitte = True; self.recus += self.avant; self.vus = self.avant
                    self.note("acquittement perdu, mais le lecteur repond")
                continue
            if self.sep:
                self.sep = False
                if c == DEMANDE:
                    self.note("le lecteur demande à passer à 1200 bauds" + ("" if self.permis else " (refusé)"))
                    if self.permis and self.etat == "standard":
                        self.essais = 1; self.passe("attend_retourne"); self._ordre()
                    elif not self.permis:
                        self.recus += b"\x13\x4c"
                elif c == INVERSE:
                    signal |= rapide
                elif c == FAIT:
                    if rapide:
                        self.faits += 1; self.acquitte = True
                        if not self.deja:
                            self.deja = True
                            self.delai = (self.t - self.debut_retourne) / MS
                            self.note(f"RETOURNEMENT RÉUSSI : acquittement reçu à 1200 bauds en {self.delai:.0f} ms")
                    else:
                        signal |= self.etat == "vers_standard"
                else:
                    self.recus += bytes((0x13, c))
            elif c == 0x13:
                self.sep = True
            else:
                self.recus.append(c)
                self.vus = (getattr(self, "vus", b"") + bytes((c,)))[-4:]
                self.fin_bloc = self.vus == b"\x1f\x3c\x38\r"
        return signal


def ton(f, t, n, a=6500):
    return struct.pack("<%dh" % n, *(int(a * math.sin(2 * math.pi * f * (t + i) / 8000)) for i in range(n)))
