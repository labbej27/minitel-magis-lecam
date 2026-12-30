#!/usr/bin/env python3
"""Faux Magis, faux LECAM et fausse carte : ./essais.py [port WebSocket] (serveur.py ou passerelle)."""
import asyncio, random, sys
import carte as C, lecam as L


async def connect(port):
    """Client WebSocket minimal, dans le rôle du Minitel."""
    r, w = await asyncio.open_connection("127.0.0.1", port)
    w.write(b"GET / HTTP/1.1\r\nHost: x\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\nSec-WebSocket-Version: 13\r\n\r\n")
    assert b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in await r.readuntil(b"\r\n\r\n")      # exemple de la RFC 6455
    return r, w


def key(w, data):
    if len(data) > 125: key(w, data[:125]); return key(w, data[125:])
    w.write(bytes([0x81, 0x80 | len(data)]) + b"abcd" + bytes(c ^ b"abcd"[i & 3] for i, c in enumerate(data)))

FICHES = [("MAMAN", "0261910001"), ("TELETEL", "3615"), ("ASTREINTE BUREAU", "0199000002")] + \
         [(f"CONTACT {i}", f"02619100{i:02}") for i in range(17)]


def bcd(n):
    return bytes.fromhex(n + "F" * (len(n) % 2))


def fiche_adn(nom, n):
    b = bcd(n)
    return (nom.encode().ljust(10, b"\xff") + bytes((len(b) + 1, 0x80)) + bytes(x >> 4 | x << 4 & 0xF0 for x in b).ljust(10, b"\xff")
            ).ljust(24, b"\xff")


DIR = b"".join(bytes((5, len(n) + 1, 0)) + n.encode() + bytes((1, len(bcd(t)))) + bcd(t) for n, t in FICHES).ljust(410, b"\xff")
VIDE = b"\xff" * 24
ADN = b"".join([fiche_adn("PAUL", "0639980123")] + [VIDE] * 5 + [fiche_adn("MARIE", "123")] + [VIDE] * 43)


class Carte:
    """GSM 11.11, juste ce qu'il faut ; tout ordre d'écriture arrête l'essai."""
    fichiers = {0x3F00: b"", 0x7F10: b"", 0x6F11: DIR, 0x6F3A: ADN}
    pere = {0x3F00: None, 0x7F10: 0x3F00, 0x6F11: 0x7F10, 0x6F3A: 0x7F10}

    def __init__(self, contenu=None, code=None, essais=3, panne=None, adn=None):
        """Sans code, tout ordre d'écriture arrête l'essai. panne : écritures réussies avant une erreur."""
        self.fichiers = dict(self.fichiers) | ({0x6F11: contenu} if contenu else {}) | ({0x6F3A: adn} if adn else {})
        if adn == b"": del self.fichiers[0x6F3A]
        self.code, self.essais, self.panne, self.presentations, self.ecritures = code, essais, panne, [], 0
        self.remise()

    def remise(self):
        self.f = self.dossier = 0x3F00; self.infos = b""; self.ouverte = False

    def ordre(self, cla, ins, p1, p2, n, data):
        if cla != 0xA0: return b"", 0x6E, 0
        if ins == 0xA4:
            f = int.from_bytes(data, "big")
            if f != 0x3F00 and self.pere.get(f) != self.dossier or f not in self.fichiers: return b"", 0x94, 4
            self.f = f
            if f < 0x6F00 or f >= 0x7F00: self.dossier = f
            if f == 0x3F00:
                self.infos = bytes.fromhex("000000003f000100040000001501020504 00") + bytes((0x80 | self.essais, 0x8A)) + bytes(14); return b"", 0x9F, 34
            i = bytearray(15); i[2:4] = len(self.fichiers[f]).to_bytes(2, "big"); i[14] = 24 if f == 0x6F3A else 0
            self.infos = bytes(i)
            return b"", 0x9F, 15
        if ins == 0xC0: return (self.infos[:n], 0x90, 0) if n <= len(self.infos) else (b"", 0x67, 15)
        if ins == 0xB0:
            o = p1 << 8 | p2; d = self.fichiers[self.f]
            return (d[o:o + n], 0x90, 0) if o + n <= len(d) else (b"", 0x67, 0)
        if ins == 0xB2:
            assert p2 == 4
            d = self.fichiers[self.f][(p1 - 1) * 24:p1 * 24]
            return (d, 0x90, 0) if d and n == 24 else (b"", 0x94, 2)
        if ins == 0x20 and self.code:
            assert (p1, p2, n) == (0, 1, 8)
            self.presentations.append(data)
            if not self.essais: return b"", 0x98, 0x40
            if data == self.code.encode().ljust(8, b"\xff"): self.essais, self.ouverte = 3, True; return b"", 0x90, 0
            self.essais -= 1; self.ouverte = False
            return b"", 0x98, 4 if self.essais else 0x40
        if ins == 0xD6 and self.code:
            o = p1 << 8 | p2; d = self.fichiers[self.f]
            if not self.ouverte: return b"", 0x98, 4
            if self.panne == 0: return b"", 0x92, 0x40
            if self.panne: self.panne -= 1
            assert self.f == 0x6F11 and o + n <= len(d)
            self.fichiers[self.f] = d[:o] + data + d[o + n:]; self.ecritures += 1
            return b"", 0x90, 0
        if ins == 0xDC and self.code:
            if not self.ouverte: return b"", 0x98, 4
            if self.panne == 0: return b"", 0x92, 0x40
            if self.panne: self.panne -= 1
            d = self.fichiers[self.f]
            assert self.f == 0x6F3A and p2 == 4 and n == 24 and 1 <= p1 <= len(d) // 24
            self.fichiers[self.f] = d[:(p1 - 1) * 24] + data + d[p1 * 24:]; self.ecritures += 1
            return b"", 0x90, 0
        raise SystemExit(f"ordre interdit {ins:02X}")


def interprete(p, carte):
    """Rend les TLV émis. Reproduit les seules instructions que nous employons."""
    r, sorties, pc = bytearray(256), [], 0
    r[7] = 0xBC
    for _ in range(3000):
        i = pc; op = p[pc]
        if op == 0x17:
            assert len(sorties) <= 15, "blocs numérotés de 0 à 14"
            return sorties
        if op & 0xF0 == 0x50:
            n = (op & 15) + 1; r[p[pc + 1]:p[pc + 1] + n] = p[pc + 2:pc + 2 + n]; pc += 2 + n
        elif op == 0x88: r[p[pc + 1]] = r[p[pc + 1]] + p[pc + 2] & 255; pc += 3
        elif op == 0x0E: pc += 1
        elif op == 0x0F: assert r[p[pc + 1]] == 0; pc += 2
        elif op in (0x0A, 0x0B):
            ra, n = p[pc + 2], p[pc + 3]
            if op == 0x0A: rte = p[pc + 4]; pc += 5; data = b""; assert n <= 32
            else: rte = p[pc + 5]; data = bytes(r[p[pc + 4]:p[pc + 4] + n]); pc += 6; assert n <= 29
            assert r[rte] == 0
            r[8] = p[i + 1]; r[9:11] = r[ra:ra + 2]; r[11] = n
            if carte: d, r[12], r[13] = carte.ordre(r[7], r[8], r[9], r[10], n, data); r[14] = 0
            else: d = b""; r[14] = 0xFB
            r[15:15 + len(d)] = d
        elif op == 0x10:
            assert p[pc + 1] in (0x90, 0xB0) and p[pc + 2] & 0x80
            s = int.from_bytes(p[pc + 2:pc + 4], "big") & 0x7FFF; s -= (s & 0x4000) * 2
            pc = i + s if (r[p[pc + 4]] == p[pc + 5]) == (p[pc + 1] == 0x90) else pc + 6
        elif op in (0x19, 0x1A):
            n = (p[pc + 1] & 31) + 1
            v = p[pc + 2:pc + 2 + n] if p[pc + 1] & 0x60 == 0x20 else bytes(r[p[pc + 2]:p[pc + 2] + n])
            pc += 2 + (n if p[pc + 1] & 0x60 == 0x20 else 1)
            if op == 0x19: sorties.append(bytes((0x78, n)) + v)      # deux SEND : deux blocs sur le vrai lecteur
        else: raise SystemExit(f"instruction inconnue {op:02X} à {pc}")
    raise SystemExit("boucle sans fin")


def reponse(blocs, crc=True, premier=0, repete=False):
    """blocs : TLV d'un bloc, ou liste. premier : à partir de ce bloc, pour une répétition."""
    if isinstance(blocs, bytes): blocs = [blocs]
    r = b""
    for n, tlv in list(enumerate(blocs))[premier:]:
        ic = (0x70 if repete else 0x60) | n
        r += b"\x1f\x3c" + (bytes((0x77, ic)) + L.code_p16(tlv + L.crc(tlv).to_bytes(2, "big")) if crc else b"\x74" + L.code_p16(tlv)) + L.FIN_LECTEUR
    return r + b"\r"


def demande(m):
    """Rang du bloc si m contient une demande de répétition du serveur."""
    i = m.find(L.REDEMANDE[:3])
    return m[i + 3] & 15 if i >= 0 and len(m) > i + 4 else None


def abime(m, taux):
    """Chaque octet a `taux` chances d'être faux (décalé d'un bit) ou perdu, sauf le CR final."""
    s = bytearray()
    for o in m[:-1]:
        t = random.random()
        if t < taux / 2: continue
        s.append(o >> 1 if t < taux else o)
    return bytes(s) + m[-1:]


async def seance(port, choix, crc=True, bruit=0, inseree=True, adn_refus=False, attendu=()):
    r, w = await connect(port)
    vu, tout, bout, etat = bytearray(), b"", asyncio.get_running_loop().time() + 50, "page"
    puce = Carte() if inseree else None
    n, derniere = 0, b""
    while asyncio.get_running_loop().time() < bout:
        try:
            d = await asyncio.wait_for(r.read(4096), 0.3); vu += d; tout += d
        except asyncio.TimeoutError: pass
        if etat == "page" and b"\x1fOA" in vu: key(w, choix); etat = "va"; vu.clear()
        elif (b := demande(vu)) is not None: vu.clear(); n += 1; key(w, abime(b"\r" + reponse(derniere, crc, b, True), bruit))
        elif L.CONNEXION in vu: vu.clear(); key(w, L.ACQUITTEMENT + b"\r")
        elif L.FIN_SERVEUR + b"\r" in vu:
            i = vu.index(L.DEBUT); it = vu[i + 2]; t = L.decode_p16(vu[i + 3 + (it & 1):vu.index(L.FIN_SERVEUR)]); vu.clear()
            if it & 2: assert not L.crc(t); t = t[:-2]
            if t[0] == 0x41:
                assert t[2] == 0x81
                tlv = bytes.fromhex("700405000500") + (bytes.fromhex("760a26bf00f0000083900000") if puce else b"")
                key(w, L.RETOURNEMENT)
            else:
                assert t[0] == 0x43 and t[-4:] == L.execute(0)
                tlv = interprete(t[4:2 + t[1]], puce)
            derniere = tlv; n += 1
            envoi = abime(reponse(tlv, crc), bruit)
            key(w, bytes(envoi))
        elif etat == "va" and b"Sommaire" in vu:
            if b"menu" in vu and b"1/2" in vu: key(w, b"\x13H"); vu.clear(); continue
            await asyncio.sleep(0.2)
            for a in attendu: assert a in tout, (choix, a, tout[-900:])
            print("ok  choix", choix.decode(), "crc" if crc else "sans crc", f"bruit {bruit}", "" if inseree else "sans carte", f"{n} échanges")
            w.close(); return
    raise SystemExit(f"ECHEC {choix} {etat} {bytes(vu)}")


async def main():
    assert L.crc(bytes.fromhex("41028118")) == 0xCDD8
    assert [f[:2] for f in C.decode_repertoire(DIR)] == FICHES
    random.seed(1)
    bon = sur = faux = 0
    for _ in range(400):                      # recoupement : jamais une réponse fausse
        t = bytes((0x78, 32, 0, 0, 26, 0x90, 0, 0)) + random.randbytes(26)
        copies = []
        while len(copies) < 8:
            copies.append(abime(reponse(t), 0.03)[:-1])
            r = L.recoupe(copies)
            if r: break
        bon += r == [(0x78, t[2:])]; faux += r is not None and r != [(0x78, t[2:])]; sur += len(copies)
    print(f"recoupement : {bon}/400 justes, {faux} faux, {sur / 400:.1f} copies en moyenne")
    assert bon >= 396 and not faux
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8191
    rep = (b"MAMAN", b"0261910001", b"3615", b"20 fiche(s)", b"CONTACT 16", b"0261910016")
    adn = (b"PAUL", b"0639980123", b"MARIE", b"\x57123", b"2 fiche(s)")
    await asyncio.gather(
        seance(port, b"1", attendu=rep), seance(port, b"1", crc=False, attendu=rep), seance(port, b"1", bruit=0.03, attendu=rep),
        seance(port, b"2", attendu=adn), seance(port, b"2", bruit=0.03, attendu=adn),
        seance(port, b"1", inseree=False, attendu=(b"Pas de carte",)), seance(port, b"3", attendu=(b"Programme execute",)))

if __name__ == "__main__":
    asyncio.run(main())
