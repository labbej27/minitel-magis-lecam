#!/usr/bin/env python3
"""Écriture sur la fausse carte : ./essais_ecriture.py [port] [graine] [cas]. Bruit dans les deux sens."""
import asyncio, random, sys
from essais import connect, key, Carte, interprete, reponse, demande, abime, bcd
import carte as C, lecam as L

ENVOI, ANNUL, SOMMAIRE = b"\x13A", b"\x13E", b"\x13F"


def image(fiches):
    return b"".join(C.Fiche(*f).brut for f in fiches).ljust(410, b"\xff")


class Magis:
    def __init__(self, port, puce, bruit):
        self.port, self.puce, self.bruit, self.vu, self.tout = port, puce, bruit, bytearray(), b""

    async def branche(self):
        self.r, self.w = await connect(self.port)
        self.t = asyncio.create_task(self.tourne())

    async def tourne(self):
        """Écran et lecteur ; l'écran s'accumule dans vu."""
        attente, derniere = b"", b""
        while d := await self.r.read(4096):
            attente += d
            while attente:
                i = attente.find(b"\x1f\x3c")
                if attente.startswith(L.CONNEXION, attente.find(b"\x1b")) and b"\x1b" in attente and (i < 0 or attente.find(b"\x1b") < i):
                    self.ecran(attente[:attente.find(b"\x1b")]); attente = attente[attente.find(b"\x1b") + 3:]
                    key(self.w, L.ACQUITTEMENT + b"\r"); continue
                if i < 0:
                    self.ecran(attente); attente = b""; break
                self.ecran(attente[:i]); f = attente.find(b"\r", i)
                if f < 0: attente = attente[i:]; break
                m, attente = attente[i:f], attente[f + 1:]
                if (b := demande(m + b"\r")) is not None:
                    key(self.w, abime(b"\r" + reponse(derniere, premier=b, repete=True), self.bruit)); continue
                t = L.decode_p16(m[4 if m[2] & 1 else 3:-3])
                if m[2] & 2:
                    if random.random() < self.bruit * 5: t = bytes((t[0] ^ 1,)) + t[1:]      # bloc abîmé à l'aller
                    if L.crc(t): key(self.w, L.REPETER + b"\x60\r"); continue
                    t = t[:-2]
                if t[0] == 0x41:
                    self.puce.remise(); key(self.w, L.RETOURNEMENT)
                    tlv = bytes.fromhex("700405000500760a26bf00f0000083900000")
                else:
                    assert t[-4:] == L.execute(0); tlv = interprete(t[4:2 + t[1]], self.puce)
                derniere = tlv; key(self.w, abime(reponse(tlv), self.bruit))
                if self.puce.traine and t[0] == 0x43 and self.puce.f == 0x3F00:
                    asyncio.create_task(self.retard())

    async def retard(self):
        """Fin de réponse en retard, relevée le 30/12 à 00:22 : elle contient E, A, M, S."""
        for o in bytes.fromhex("1f3c77715e424040404f7041454d5341404055405048454243604040460677521f3c380d"):
            await asyncio.sleep(0.06); key(self.w, bytes((o,)))

    def ecran(self, d):
        self.vu += d; self.tout += d

    async def attend(self, *textes, delai=50):
        for _ in range(int(delai / 0.05)):
            for t in textes:
                if (i := self.vu.find(t)) >= 0:
                    del self.vu[:i + len(t)]; return t
            await asyncio.sleep(0.05)
        raise SystemExit(f"ECHEC attendu {textes}, vu {bytes(self.vu[-700:])}")

    async def tape(self, *touches):
        await asyncio.sleep(0.15)
        for t in touches:
            key(self.w, t); await asyncio.sleep(0.03)

    async def lit(self, choix=b"1"):
        await self.branche(); await self.attend(b"\x1fOA"); await self.tape(choix)
        await self.attend(b"E Ecrire"); await self.attend(b"menu")

    async def fin(self):
        self.w.close(); self.t.cancel()


A = [("ALPHA", "801"), ("BETA (I)", "0261910001"), ("GAMMA", "3615"), ("DELTA", "12"), ("EPSILON", "0199000002")]


async def cas(nom, port, bruit, gestes, attendu, final, contenu=A, n_codes=None, traine=False, **puce):
    if len(sys.argv) > 3 and sys.argv[3] not in nom: return
    m = Magis(port, Carte(image(contenu), **puce), bruit)
    m.puce.traine = traine
    await m.lit()
    await gestes(m)
    if attendu: await m.attend(attendu)
    d = m.puce.fichiers[0x6F11]
    assert d == image(final), (nom, C.decode_repertoire(d))
    if n_codes is not None: assert len(m.puce.presentations) == n_codes, (nom, m.puce.presentations)
    await m.fin()
    print("ok ", nom, "| codes présentés", len(m.puce.presentations), "| écritures", m.puce.ecritures, "| essais restants", m.puce.essais, flush=True)
    return m


def adn(fiches, nombre=12, brutes=()):
    """Image de 6F3A : {rang: (nom, numéro)}, et des fiches brutes."""
    d = dict(brutes) | {r: C.FicheAdn.neuve(r, *f, 24).brut for r, f in fiches.items()}
    return b"".join(d.get(r, b"\xff" * 24) for r in range(1, nombre + 1))


async def cas_adn(nom, port, bruit, gestes, attendu, final, contenu, n_codes=None, choix=b"2", **puce):
    if len(sys.argv) > 3 and sys.argv[3] not in nom: return
    m = Magis(port, Carte(image(A), adn=contenu, **puce), bruit)
    m.puce.traine = False
    if choix:
        await m.branche(); await m.attend(b"\x1fOA"); await m.tape(choix)
        if gestes: await m.attend(b"E Ecrire"); await m.attend(b"menu")
    if gestes: await gestes(m)
    if attendu: await m.attend(attendu)
    d = m.puce.fichiers.get(0x6F3A, b"")
    assert d == final, (nom, [(f.rang, f.nom, f.numero) for f in C.fiches_adn(d, 24)])
    assert m.puce.fichiers[0x6F11] == image(A)
    if n_codes is not None: assert len(m.puce.presentations) == n_codes, (nom, m.puce.presentations)
    await m.fin()
    print("ok ", nom, "| codes présentés", len(m.puce.presentations), "| écritures", m.puce.ecritures, "| essais restants", m.puce.essais, flush=True)


async def ajoute(m):
    await m.tape(b"a"); await m.attend(b"Nom"); await m.tape(*[bytes((c,)) for c in b"Zoex"], b"\x13G", ENVOI)
    await m.attend(b"Numero :"); await m.tape(*[bytes((c,)) for c in b"0912"], ENVOI)
    await m.attend(b"Ajoutee"); await m.tape(b"e"); await m.attend(b"Code :")


async def code(m, c):
    await m.tape(*[bytes((x,)) for x in c], ENVOI); await m.attend(b"Presenter le code " + c); await m.tape(ENVOI)


async def main():
    port, graine = int(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 1
    random.seed(graine); b = 0.025
    Z = A + [("Zoe", "0912")]

    async def simple(m): await ajoute(m); await m.tape(ENVOI)

    async def autre(m):
        await ajoute(m); await m.tape(ENVOI)
        await m.attend(b"Code 0000 refuse, reste 2 essais"); await m.attend(b"Code :"); await code(m, b"4729")

    async def deux_faux(m):
        await ajoute(m); await m.tape(ENVOI)
        await m.attend(b"reste 2 essais"); await m.attend(b"Code :"); await code(m, b"0000")
        await m.attend(b"vient d'etre refuse"); await m.attend(b"Code :"); await code(m, b"1111")

    async def deux_essais(m):
        await ajoute(m); await m.tape(ENVOI)
        await m.attend(b"ne reste que 2"); await m.attend(b"Code :"); await code(m, b"4729")

    async def supprime(m):
        await m.tape(b"S"); await m.attend(b"numero :"); await m.tape(b"1", ENVOI)
        await m.attend(b"Supprimer ALPHA"); await m.tape(ENVOI); await m.attend(b"Supprimee")
        await m.tape(b"M"); await m.attend(b"numero :"); await m.tape(b"2", ENVOI)
        await m.attend(b"Nom    :"); await m.tape(b"2", ENVOI); await m.attend(b"Numero :"); await m.tape(ENVOI)
        await m.attend(b"Modifiee"); await m.tape(b"E"); await m.attend(b"Code :"); await m.tape(ENVOI)

    async def panne(m):
        """L'écriture casse au 2e bloc, on raccroche, on rappelle et on remet la carte."""
        await supprime(m); await m.attend(b"Interrompue !"); m.puce.panne = 0
        assert m.puce.fichiers[0x6F11] not in (image(m.depart), image(m.voulu)); m.w.close(); m.t.cancel()
        m.vu.clear(); await m.branche(); await m.attend(b"\x1fOA"); await m.tape(b"4"); await m.attend(b"Sommaire : menu"); await m.tape(b"1")
        await m.attend(b"CONTENU A REMETTRE"); await m.attend(b"fin"); await m.tape(SOMMAIRE)
        await m.attend(b"Remettre ce contenu"); await m.tape(ENVOI); await m.attend(b"Code :"); await m.tape(ENVOI)
        await m.attend(b"Refaites le choix 4"); m.puce.panne = None          # la remise casse aussi, avant tout octet
        await m.tape(b"4"); await m.attend(b"Sommaire : menu"); await m.tape(b"1"); await m.attend(b"CONTENU A REMETTRE"); await m.attend(b"fin"); await m.tape(SOMMAIRE)
        await m.attend(b"Remettre ce contenu"); await m.tape(ENVOI); await m.attend(b"Code :"); await m.tape(ENVOI)
        await m.attend(b"remise comme avant")

    async def change(m):
        d = m.puce.fichiers[0x6F11]; m.puce.fichiers[0x6F11] = image(P[1:]); await ajoute(m); await m.tape(ENVOI)

    async def retard(m):
        await simple(m); await m.attend(b"Reste 1 essai"); m.vu.clear(); await asyncio.sleep(3)
        assert not m.vu, bytes(m.vu)

    async def renonce(m): await ajoute(m); await m.tape(ANNUL)

    async def adn_supprime(m):
        await m.tape(b"S"); await m.attend(b"numero :"); await m.tape(b"1", ENVOI)
        await m.attend(b"Supprimer PAUL"); await m.tape(ENVOI); await m.attend(b"Supprimee")
        await m.tape(b"M"); await m.attend(b"numero :"); await m.tape(b"1", ENVOI)
        await m.attend(b"Nom    :"); await m.tape(b"2", ENVOI); await m.attend(b"Numero :"); await m.tape(b"4", ENVOI)
        await m.attend(b"Modifiee"); await m.tape(b"E"); await m.attend(b"Code :"); await m.tape(ENVOI)

    async def adn_panne(m):
        await adn_supprime(m); await m.attend(b"Interrompue !"); m.puce.panne = None
        assert m.puce.fichiers[0x6F3A] not in (D, DS); m.w.close(); m.t.cancel()
        m.vu.clear(); await m.branche(); await m.attend(b"\x1fOA"); await adn_annule(m)

    async def adn_annule(m):
        await m.tape(b"4"); await m.attend(b"Sommaire : menu"); await m.tape(b"2")
        await m.attend(b"FICHES A REMETTRE"); await m.attend(b"PAUL"); await m.attend(b"fin"); await m.tape(SOMMAIRE)
        await m.attend(b"Remettre ce contenu"); await m.tape(ENVOI); await m.attend(b"Code :"); await m.tape(ENVOI)
        await m.attend(b"remise comme avant")

    async def adn_inconnue(m):
        """Une carte vide, d'un autre appelant, ne doit rien montrer des copies."""
        await m.branche(); await m.attend(b"\x1fOA"); await m.tape(b"4")
        await m.attend(b"Sommaire : menu"); await m.tape(b"2"); await m.attend(b"Pas d'ecriture connue")
        assert b"PAUL" not in m.tout and b"SEUL" not in m.tout

    async def adn_plein(m): await m.tape(b"a")

    async def adn_vide_seule(m):
        """Supprimer l'unique fiche, puis annuler dans le même appel."""
        await m.tape(b"S"); await m.attend(b"numero :"); await m.tape(b"1", ENVOI); await m.attend(b"Supprimer SEUL"); await m.tape(ENVOI)
        await m.attend(b"Supprimee"); await m.tape(b"E"); await m.attend(b"Code :"); await m.tape(ENVOI); await m.attend(b"ecrite et verifiee")
        await m.tape(SOMMAIRE); await m.attend(b"\x1fOA"); seule.set()
        await m.tape(b"4"); await m.attend(b"Sommaire : menu"); await m.tape(b"2"); await m.attend(b"SEUL"); await m.attend(b"fin"); await m.tape(SOMMAIRE)
        await m.attend(b"Remettre ce contenu"); await m.tape(ENVOI); await m.attend(b"Code :"); await m.tape(ENVOI)
        await m.attend(b"remise comme avant")

    async def adn_apres_seule(m): await seule.wait(); await adn_inconnue(m)

    seule = asyncio.Event()
    if len(sys.argv) > 3 and "autre" in sys.argv[3]: seule.set()
    # fiche 7 : sans nom ; fiche 9 : numéro prolongé dans un autre fichier (EXT1), à ne pas perdre
    brutes = {7: b"\xff" * 10 + bytes.fromhex("0380 2143") + b"\xff" * 10, 9: b"LONG      " + bytes.fromhex("0b80") + b"\x21" * 10 + b"\xff\x01"}
    D = adn({1: ("PAUL", "0639980123"), 4: ("MARIE", "123")}, brutes=brutes)
    DA = adn({1: ("PAUL", "0639980123"), 2: ("Zoe", "0912"), 4: ("MARIE", "123")}, brutes=brutes)
    DS = adn({4: ("MARIE2", "1234")}, brutes=brutes)
    PLEIN, SEUL = adn({r: (f"N{r}", "12") for r in range(1, 5)}, 4), adn({3: ("SEUL", "3615")}, 5)

    S = [("BETA (I)", "0261910001"), ("GAMMA2", "3615"), ("DELTA", "12"), ("EPSILON", "0199000002")]
    P = [("ALPHA", "801")] + [(n + "p", t) for n, t in A[1:]]
    V = [P[1], ("GAMMAp2", "3615")] + P[3:]
    Magis.depart, Magis.voulu = P, V
    FAIT = b"ecrite et verifiee"
    await asyncio.gather(
        cas("0000 accepté", port, 0, simple, FAIT, Z, code="0000", n_codes=1),
        cas("0000 accepté, ligne bruitée", port, b, simple, FAIT, Z, code="0000", n_codes=1),
        cas("0000 refusé puis bon code", port, b, autre, FAIT, Z, code="4729", n_codes=2),
        cas("deux codes faux : arrêt à 1 essai", port, b, deux_faux, b"reste 1 essai", A, code="4729", n_codes=2),
        cas("déjà 2 essais : 0000 non présenté", port, b, deux_essais, FAIT, Z, code="4729", essais=2, n_codes=1),
        cas("1 essai : rien n'est présenté", port, b, simple, b"Reste 1 essai", A, code="0000", essais=1, n_codes=0),
        cas("suppression et modification", port, b, supprime, FAIT, S, code="0000", n_codes=1),
        cas("panne puis remise en état", port, b, panne, None, P, contenu=P, code="0000", panne=1, n_codes=3),
        cas("autre carte : refus", port, b, change, b"a change", P[1:], contenu=P, code="0000", n_codes=0),
        cas("réponse en retard : pas de fausses touches", port, 0, retard, None, A, code="0000", essais=1, n_codes=0, traine=True),
        cas_adn("6F3A : ajout", port, b, simple, b"ecrite et verifiee", DA, D, code="0000", n_codes=1),
        cas_adn("6F3A : 0000 refusé puis bon code", port, b, autre, b"ecrite et verifiee", DA, D, code="4729", n_codes=2),
        cas_adn("6F3A : suppression et modification", port, b, adn_supprime, b"ecrite et verifiee", DS, D, code="0000", n_codes=1),
        cas_adn("6F3A : panne puis remise en état", port, b, adn_panne, None, D, D, code="0000", panne=1, n_codes=2),
        cas_adn("6F3A : plein", port, 0, adn_plein, b"Plus de fiche libre", PLEIN, PLEIN, code="0000", n_codes=0),
        cas_adn("6F3A : dernière fiche supprimée puis remise", port, 0, adn_vide_seule, None, SEUL, SEUL, code="0000", n_codes=2),
        cas_adn("6F3A : carte vide d'un autre appelant", port, 0, adn_apres_seule, None, adn({}, 5), adn({}, 5), code="0000", n_codes=0, choix=None),
        cas_adn("6F3A : carte sans ce fichier", port, 0, None, b"n'a pas de 2e repertoire", b"", b"", code="0000", n_codes=0),
        cas("abandon au code", port, 0, renonce, b"Rien n'a ete ecrit", A, code="0000", n_codes=0))

if __name__ == "__main__":
    asyncio.run(main())
