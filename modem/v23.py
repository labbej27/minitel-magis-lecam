"""Accès à libv23.so (v23.c)."""
import ctypes
import os

L = ctypes.CDLL(os.environ.get("LIBV23") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "libv23.so"))
P, I, F, B = ctypes.c_void_p, ctypes.c_int, ctypes.c_float, ctypes.c_char_p
for nom, ret, args in (("cree", P, []), ("libere", None, [P]), ("regle", None, [P, I, F]), ("ecrit", I, [P, B, I]), ("reste", I, [P]), ("vide", None, [P]),
                       ("son", None, [P, P, I]), ("recoit", I, [P, B, I]), ("octets", P, [P]), ("niveaux", None, [B, I, P, I, P])):
    f = getattr(L, "v23_" + nom)
    f.restype, f.argtypes = ret, args


def pair(c):
    """Sept bits et la parité paire."""
    c &= 127
    return c | (bin(c).count("1") & 1) << 7


class Modem:
    def __init__(self, dbm=-22.0):
        self.c, self.dbm = L.v23_cree(), dbm

    def ferme(self):
        if self.c:
            L.v23_libere(self.c)
            self.c = None

    def regle(self, appele):
        """appele : émet à 1200 et reçoit à 75. Sinon l'inverse."""
        L.v23_regle(self.c, bool(appele), self.dbm)

    def ecrit(self, d):
        """Met des caractères de 7 bits en file, et rend le nombre accepté."""
        return L.v23_ecrit(self.c, bytes(map(pair, d)), len(d))

    def reste(self):
        return L.v23_reste(self.c)

    def vide(self):
        L.v23_vide(self.c)

    def recoit(self, pcm):
        n = L.v23_recoit(self.c, pcm, len(pcm) // 2)
        return ctypes.string_at(L.v23_octets(self.c), n) if n else b""

    def son(self, n):
        b = ctypes.create_string_buffer(2 * n)
        L.v23_son(self.c, b, n)
        return b.raw


def niveaux(pcm, *freqs):
    """Amplitude efficace autour de chaque fréquence, puis en tout."""
    o = (F * (len(freqs) + 1))()
    L.v23_niveaux(pcm, len(pcm) // 2, (F * len(freqs))(*freqs), len(freqs), o)
    return list(o)
